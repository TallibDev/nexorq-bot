import asyncio
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from nexorq.delivery.schedule import digest_slots, quiet_now
from nexorq.domain.models import Article, Delivery, Receipt, SystemState, User, utcnow
from nexorq.domain.store import Store, cancel_pending, matches_article
from nexorq.telegram.i18n import tr


def digest_text(articles: list[Article], kind: str, language: str = "ru") -> tuple[str, list[int]]:
    heading = {
        "morning": "Утренняя сводка",
        "evening": "Вечерняя сводка",
        "urgent": "Важное событие",
    }[kind]
    text_value = f"NEXORQ · {tr(language, heading)}\n"
    ids = []
    for article in articles:
        entry = (
            f"\n{article.title[:200]}\n{article.source_name} · "
            f"{article.published_at:%d.%m %H:%M} UTC\n{article.url}\n"
        )
        if len(text_value) + len(entry) > 3800:
            continue
        text_value += entry
        ids.append(article.id)
        if len(ids) >= 5:
            break
    return text_value, ids


class DeliveryService:
    def __init__(self, store: Store, clock=utcnow):
        self.store = store
        self.clock = clock

    async def prepare(self, now: datetime | None = None) -> int:
        now = now or utcnow()
        if await self.store.delivery_paused():
            return 0
        count, after = 0, 0
        while True:
            async with self.store.sessions() as session:
                ids = list(
                    (
                        await session.scalars(
                            select(User.telegram_id)
                            .where(
                                User.telegram_id > after,
                                User.blocked.is_(False),
                                User.timezone_confirmed.is_(True),
                            )
                            .order_by(User.telegram_id)
                            .limit(200)
                        )
                    ).all()
                )
            if not ids:
                return count
            after = ids[-1]
            for user_id in ids:
                count += await self._prepare_user(user_id, now)

    async def _prepare_user(self, user_id: int, now: datetime) -> int:
        async with self.store.sessions.begin() as session:
            user = await session.scalar(
                select(User).where(User.telegram_id == user_id).with_for_update()
            )
            if user is None or user.blocked or not user.timezone_confirmed or quiet_now(user, now):
                return 0
            received = set(
                (
                    await session.scalars(
                        select(Receipt.article_id).where(Receipt.user_id == user_id)
                    )
                ).all()
            )
            pending = list(
                (
                    await session.scalars(
                        select(Delivery).where(
                            Delivery.user_id == user_id, Delivery.status.in_(("pending", "sending"))
                        )
                    )
                ).all()
            )
            for job in pending:
                received.update(job.article_ids)
            articles = list(
                (
                    await session.scalars(
                        select(Article)
                        .where(
                            Article.published_at >= now - timedelta(hours=24),
                            Article.published_at <= now + timedelta(minutes=5),
                        )
                        .order_by(Article.published_at.desc())
                        .limit(500)
                    )
                ).all()
            )
            relevant = [
                a
                for a in articles
                if a.id not in received and matches_article(user, a, notifications=True)
            ]
            count = 0
            for slot, kind in digest_slots(user, now):
                content, article_ids = digest_text(relevant, kind, user.language)
                if not article_ids:
                    continue
                job_id = await session.scalar(
                    insert(Delivery)
                    .values(
                        user_id=user_id,
                        slot_key=slot,
                        kind=kind,
                        revision=user.revision,
                        article_ids=article_ids,
                        payload=content,
                        due_at=now,
                    )
                    .on_conflict_do_nothing(index_elements=[Delivery.user_id, Delivery.slot_key])
                    .returning(Delivery.id)
                )
                if job_id:
                    count += 1
                    received.update(article_ids)
                    relevant = [a for a in relevant if a.id not in received]
            if user.urgent_enabled:
                local = now.astimezone(ZoneInfo(user.timezone))
                start = datetime.combine(
                    local.date(), time.min, ZoneInfo(user.timezone)
                ).astimezone(UTC)
                day_jobs = list(
                    (
                        await session.scalars(
                            select(Delivery).where(
                                Delivery.user_id == user_id,
                                Delivery.kind == "urgent",
                                Delivery.created_at >= start,
                                Delivery.status.in_(("pending", "sending", "sent", "unknown")),
                            )
                        )
                    ).all()
                )
                quota = max(0, user.urgent_limit - len(day_jobs))
                for article in relevant:
                    if quota <= 0:
                        break
                    if (
                        article.id in received
                        or not article.urgent_approved
                        or not article.urgent_at
                        or article.urgent_at < now - timedelta(hours=6)
                    ):
                        continue
                    content, article_ids = digest_text([article], "urgent", user.language)
                    if not article_ids:
                        continue
                    job_id = await session.scalar(
                        insert(Delivery)
                        .values(
                            user_id=user_id,
                            slot_key=f"urgent:{article.id}",
                            kind="urgent",
                            revision=user.revision,
                            article_ids=article_ids,
                            payload=content,
                            due_at=now,
                            created_at=now,
                        )
                        .on_conflict_do_nothing(
                            index_elements=[Delivery.user_id, Delivery.slot_key]
                        )
                        .returning(Delivery.id)
                    )
                    if job_id:
                        count += 1
                        quota -= 1
                        received.add(article.id)
            return count

    async def claim(self, now: datetime | None = None) -> Delivery | None:
        now = now or utcnow()
        if await self.store.delivery_paused():
            return None
        async with self.store.sessions.begin() as session:
            # A crashed request may already have reached Telegram. Never retry it blindly.
            await session.execute(
                update(Delivery)
                .where(
                    Delivery.status == "sending", Delivery.claimed_at < now - timedelta(minutes=5)
                )
                .values(status="unknown")
            )
            job = await session.scalar(
                select(Delivery)
                .where(Delivery.status == "pending", Delivery.due_at <= now)
                .order_by(Delivery.due_at, Delivery.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if job is None:
                return None
            job.status, job.claimed_at, job.attempts = "sending", now, job.attempts + 1
            return job

    async def send(self, claimed: Delivery, bot, now: datetime | None = None) -> None:
        current_time = now is None
        now = now or self.clock()
        # Serialize against settings/deletion. The user lock is held until the
        # bounded Telegram request completes, so confirmed deletion cannot race it.
        async with self.store.sessions.begin() as session:
            user = await session.scalar(
                select(User).where(User.telegram_id == claimed.user_id).with_for_update()
            )
            if user is None:
                return
            job = await session.scalar(
                select(Delivery).where(Delivery.id == claimed.id).with_for_update()
            )
            if job is None or job.status != "sending":
                return
            state = await session.scalar(
                select(SystemState).where(SystemState.key == "delivery").with_for_update(read=True)
            )
            if state and state.value.get("paused"):
                job.status, job.due_at = "pending", now + timedelta(minutes=1)
                return
            if (
                user.blocked
                or user.revision != job.revision
                or not user.timezone_confirmed
                or (job.kind == "urgent" and not user.urgent_enabled)
                or (job.kind in ("morning", "evening") and not getattr(user, job.kind + "_enabled"))
            ):
                job.status = "cancelled"
                await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
                return
            if job.created_at < now - timedelta(hours=24):
                job.status = "cancelled"
                await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
                return
            if quiet_now(user, now):
                job.status, job.due_at = "pending", now + timedelta(minutes=1)
                return
            articles = list(
                (
                    await session.scalars(select(Article).where(Article.id.in_(job.article_ids)))
                ).all()
            )
            if len(articles) != len(job.article_ids) or any(
                not matches_article(user, a, notifications=True) for a in articles
            ):
                job.status = "cancelled"
                await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
                return
            existing = list(
                (
                    await session.scalars(
                        select(Receipt).where(
                            Receipt.user_id == user.telegram_id,
                            Receipt.article_id.in_(job.article_ids),
                        )
                    )
                ).all()
            )
            if any(receipt.delivery_id != job.id for receipt in existing):
                job.status = "cancelled"
                await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
                return
            # Reservations must survive crashes together with the persisted
            # sending state. They are inserted below before any network request
            # in a separate committed transaction (see reserve()).
        if not await self.reserve(claimed):
            return
        await self._send_reserved(claimed, bot, None if current_time else now)

    async def reserve(self, claimed: Delivery) -> bool:
        async with self.store.sessions.begin() as session:
            user = await session.scalar(
                select(User).where(User.telegram_id == claimed.user_id).with_for_update()
            )
            if user is None:
                return False
            job = await session.get(Delivery, claimed.id)
            if job is None or job.status != "sending" or user.revision != job.revision:
                if job:
                    job.status = "cancelled"
                    await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
                return False
            for article_id in job.article_ids:
                receipt = await session.get(Receipt, (job.user_id, article_id))
                if receipt and receipt.delivery_id != job.id:
                    job.status = "cancelled"
                    await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
                    return False
            for article_id in job.article_ids:
                await session.execute(
                    insert(Receipt)
                    .values(user_id=job.user_id, article_id=article_id, delivery_id=job.id)
                    .on_conflict_do_nothing()
                )
            return True

    async def _send_reserved(self, claimed: Delivery, bot, now: datetime | None) -> None:
        async with self.store.sessions.begin() as session:
            user = await session.scalar(
                select(User).where(User.telegram_id == claimed.user_id).with_for_update()
            )
            if user is None:
                return
            job = await session.scalar(
                select(Delivery).where(Delivery.id == claimed.id).with_for_update()
            )
            if job is None or job.status != "sending":
                return
            await session.execute(
                insert(SystemState)
                .values(key="delivery", value={"paused": False})
                .on_conflict_do_nothing()
            )
            state = await session.scalar(
                select(SystemState).where(SystemState.key == "delivery").with_for_update(read=True)
            )
            now = now or self.clock()
            if job.kind == "urgent" and job.claimed_at is not None:
                zone = ZoneInfo(user.timezone)
                if job.claimed_at.astimezone(zone).date() != now.astimezone(zone).date():
                    # Commit the actual attempt day before networking. Reacquire
                    # the user lock and recheck settings after releasing it.
                    job.claimed_at = now
                    await session.commit()
                    return await self._send_reserved(claimed, bot, now)
            if user.blocked or user.revision != job.revision:
                job.status = "cancelled"
                await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
                return
            if quiet_now(user, now) or (state and state.value.get("paused")):
                job.status, job.due_at = "pending", now + timedelta(minutes=1)
                return
            if job.kind in ("morning", "evening") and (job.slot_key, job.kind) not in digest_slots(
                user, now
            ):
                job.status = "cancelled"
                await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
                return
            if job.kind == "urgent":
                zone = ZoneInfo(user.timezone)
                day = now.astimezone(zone).date()
                start = datetime.combine(day, time.min, zone).astimezone(UTC)
                end = datetime.combine(day + timedelta(days=1), time.min, zone).astimezone(UTC)
                used = await session.scalar(
                    select(func.count())
                    .select_from(Delivery)
                    .where(
                        Delivery.user_id == user.telegram_id,
                        Delivery.kind == "urgent",
                        Delivery.id != job.id,
                        or_(
                            and_(
                                Delivery.status == "sent",
                                Delivery.sent_at >= start,
                                Delivery.sent_at < end,
                            ),
                            and_(
                                Delivery.status.in_(("unknown", "sending")),
                                Delivery.claimed_at >= start - timedelta(seconds=20),
                                Delivery.claimed_at < end,
                            ),
                        ),
                    )
                )
                if used >= user.urgent_limit:
                    job.status = "cancelled"
                    await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
                    return
            try:
                async with asyncio.timeout(20):
                    response = await bot.send_message(
                        chat_id=user.chat_id,
                        text=job.payload,
                        parse_mode=None,
                        disable_web_page_preview=True,
                        request_timeout=15,
                    )
            except TelegramRetryAfter as error:
                if job.attempts >= 5:
                    job.status = "failed"
                    await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
                else:
                    job.status, job.due_at = (
                        "pending",
                        now + timedelta(seconds=max(1, min(error.retry_after, 86400))),
                    )
            except TelegramForbiddenError:
                user.blocked, job.status = True, "failed"
                await cancel_pending(session, user.telegram_id)
                await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
            except TelegramBadRequest:
                job.status = "failed"
                await session.execute(delete(Receipt).where(Receipt.delivery_id == job.id))
            except asyncio.CancelledError:
                job.status = "unknown"
                # Commit unknown before allowing shutdown to propagate.
                await session.commit()
                raise
            except Exception:
                job.status = "unknown"
            else:
                job.status, job.sent_at = "sent", getattr(response, "date", None) or now

    async def tick(self, bot, now: datetime | None = None, limit: int = 20) -> int:
        await self.prepare(now or self.clock())
        sent = 0
        for _ in range(limit):
            job = await self.claim(self.clock())
            if job is None:
                break
            await self.send(job, bot)
            sent += 1
            await asyncio.sleep(0.05)
        return sent
