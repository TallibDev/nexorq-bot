from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from nexorq.domain.models import Delivery, Receipt, User
from tests.integration.test_store import seed_article

pytestmark = pytest.mark.integration


async def prepared(store, user_id=82000001):
    await store.ensure_user(user_id, user_id)
    now = datetime.now(UTC)
    await store.update_user(
        user_id,
        timezone="UTC",
        timezone_confirmed=True,
        morning_enabled=True,
        morning_time=now.strftime("%H:%M"),
        quiet_enabled=False,
    )
    article_id = await seed_article(store)
    return user_id, article_id, now


async def test_unique_slot_and_settings_revision_cancel_stale_delivery(mvp_store):
    from nexorq.delivery.worker import DeliveryService

    user_id, _, now = await prepared(mvp_store)
    service = DeliveryService(mvp_store)
    assert await service.prepare(now) == 1
    assert await service.prepare(now) == 0
    await mvp_store.update_user(user_id, topics=["science"])
    assert await service.claim(now) is None
    async with mvp_store.sessions() as session:
        delivery = await session.scalar(select(Delivery))
        assert delivery.status == "cancelled"


async def test_claim_once_unknown_never_retried_and_reserves_receipt(mvp_store):
    from nexorq.delivery.worker import DeliveryService

    _, article_id, now = await prepared(mvp_store)
    service = DeliveryService(mvp_store)
    await service.prepare(now)
    job = await service.claim(now)
    assert job is not None
    assert await service.claim(now) is None

    class AmbiguousBot:
        async def send_message(self, **kwargs):
            raise TimeoutError("synthetic transport failure")

    await service.send(job, AmbiguousBot(), now)
    assert await service.claim(now + timedelta(hours=1)) is None
    async with mvp_store.sessions() as session:
        assert (await session.get(Delivery, job.id)).status == "unknown"
        assert await session.scalar(select(Receipt)) is not None


async def test_deleted_user_never_sends_a_claimed_job(mvp_store):
    from nexorq.delivery.worker import DeliveryService

    user_id, _, now = await prepared(mvp_store)
    service = DeliveryService(mvp_store)
    await service.prepare(now)
    job = await service.claim(now)
    await mvp_store.delete_user(user_id)

    class MustNotSend:
        async def send_message(self, **kwargs):
            raise AssertionError("Deleted user must never receive a message")

    await service.send(job, MustNotSend(), now)
    async with mvp_store.sessions() as session:
        assert await session.get(User, user_id) is None


async def test_digest_expires_after_two_hour_delivery_window(mvp_store):
    from nexorq.delivery.worker import DeliveryService

    _, _, now = await prepared(mvp_store)
    service = DeliveryService(mvp_store)
    await service.prepare(now)
    job = await service.claim(now + timedelta(hours=3))

    class RecordingBot:
        called = False

        async def send_message(self, **kwargs):
            self.called = True

    bot = RecordingBot()
    await service.send(job, bot, now + timedelta(hours=3))
    assert not bot.called
    async with mvp_store.sessions() as session:
        assert (await session.get(Delivery, job.id)).status == "cancelled"


async def test_settings_change_releases_retry_after_reservations(mvp_store):
    from aiogram.exceptions import TelegramRetryAfter
    from aiogram.methods import SendMessage

    from nexorq.delivery.worker import DeliveryService

    user_id, _, now = await prepared(mvp_store)
    service = DeliveryService(mvp_store)
    await service.prepare(now)
    job = await service.claim(now)

    class RateLimitedBot:
        async def send_message(self, **kwargs):
            raise TelegramRetryAfter(SendMessage(chat_id=user_id, text="fixture"), "retry", 60)

    await service.send(job, RateLimitedBot(), now)
    await mvp_store.update_user(user_id, morning_time="10:30")
    async with mvp_store.sessions() as session:
        assert (await session.get(Delivery, job.id)).status == "cancelled"
        assert await session.scalar(select(Receipt)) is None


async def test_cross_day_urgent_jobs_obey_send_day_limit(mvp_store):
    from nexorq.delivery.worker import DeliveryService

    user_id, article_id, now = await prepared(mvp_store)
    await mvp_store.update_user(user_id, urgent_enabled=True, urgent_limit=1)
    user = await mvp_store.get_user(user_id)
    async with mvp_store.sessions.begin() as session:
        session.add(
            Delivery(
                user_id=user_id,
                slot_key="urgent:previous",
                kind="urgent",
                revision=user.revision,
                article_ids=[],
                payload="already sent",
                status="sent",
                due_at=now,
                claimed_at=now,
                sent_at=now,
            )
        )
        job = Delivery(
            user_id=user_id,
            slot_key="urgent:carried",
            kind="urgent",
            revision=user.revision,
            article_ids=[article_id],
            payload="carried",
            created_at=now - timedelta(hours=1),
            status="pending",
            due_at=now,
        )
        session.add(job)
    service = DeliveryService(mvp_store)
    claimed = await service.claim(now)

    class RecordingBot:
        called = False

        async def send_message(self, **kwargs):
            self.called = True

    bot = RecordingBot()
    await service.send(claimed, bot, now)
    assert not bot.called


async def test_batch_rechecks_quiet_start_between_messages(mvp_store):
    from nexorq.delivery.worker import DeliveryService

    user_id, article_id, _ = await prepared(mvp_store)
    second_article = await seed_article(mvp_store, suffix="two")
    await mvp_store.update_user(
        user_id,
        morning_enabled=False,
        urgent_enabled=True,
        quiet_enabled=True,
        quiet_start="23:00",
        quiet_end="07:00",
    )
    user = await mvp_store.get_user(user_id)
    before = datetime.now(UTC).replace(hour=22, minute=59, second=59)
    after = before + timedelta(seconds=2)
    current = [before]
    async with mvp_store.sessions.begin() as session:
        for index, aid in enumerate((article_id, second_article)):
            session.add(
                Delivery(
                    user_id=user_id,
                    slot_key=f"urgent:{aid}",
                    kind="urgent",
                    revision=user.revision,
                    article_ids=[aid],
                    payload=f"news {index}",
                    due_at=before,
                    created_at=before,
                )
            )

    class AdvancingBot:
        calls = 0

        async def send_message(self, **kwargs):
            self.calls += 1
            current[0] = after

    bot = AdvancingBot()
    await DeliveryService(mvp_store, clock=lambda: current[0]).tick(bot)
    assert bot.calls == 1
    async with mvp_store.sessions() as session:
        jobs = list((await session.scalars(select(Delivery).order_by(Delivery.id))).all())
        assert [job.status for job in jobs] == ["sent", "pending"]


async def test_quota_counts_actual_sent_day_instead_of_claim_day(mvp_store):
    from nexorq.delivery.worker import DeliveryService

    user_id, article_id, _ = await prepared(mvp_store)
    await mvp_store.update_user(user_id, morning_enabled=False, urgent_enabled=True, urgent_limit=1)
    user = await mvp_store.get_user(user_id)
    today = datetime.now(UTC).replace(hour=0, minute=0, second=10, microsecond=0)
    async with mvp_store.sessions.begin() as session:
        session.add(
            Delivery(
                user_id=user_id,
                slot_key="urgent:sent-over-midnight",
                kind="urgent",
                revision=user.revision,
                article_ids=[],
                payload="sent",
                status="sent",
                claimed_at=today - timedelta(seconds=20),
                sent_at=today,
                created_at=today - timedelta(minutes=1),
                due_at=today,
            )
        )
        session.add(
            Delivery(
                user_id=user_id,
                slot_key="urgent:next",
                kind="urgent",
                revision=user.revision,
                article_ids=[article_id],
                payload="next",
                due_at=today,
                created_at=today,
            )
        )
    service = DeliveryService(mvp_store)
    job = await service.claim(today)

    class RecordingBot:
        called = False

        async def send_message(self, **kwargs):
            self.called = True

    bot = RecordingBot()
    await service.send(job, bot, today)
    assert not bot.called
