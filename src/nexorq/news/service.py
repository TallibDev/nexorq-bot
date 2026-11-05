import hashlib
import logging
from datetime import timedelta

from sqlalchemy import delete, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert

from nexorq.domain.models import Article, Audit, Conversation, Delivery, Favorite, Source, utcnow
from nexorq.domain.store import Store
from nexorq.news.feeds import SOURCES, fetch_feed

logger = logging.getLogger(__name__)


class NewsService:
    def __init__(self, store: Store, interval: int = 600, fetcher=fetch_feed):
        self.store, self.interval, self.fetcher = store, interval, fetcher

    async def initialize(self) -> None:
        async with self.store.sessions.begin() as session:
            for spec in SOURCES:
                await session.execute(
                    insert(Source)
                    .values(
                        key=spec.key,
                        name=spec.name,
                        url=spec.url,
                        category=spec.category,
                        terms_url=spec.terms_url,
                        notice=spec.notice,
                    )
                    .on_conflict_do_update(
                        index_elements=[Source.key],
                        set_={
                            "name": spec.name,
                            "url": spec.url,
                            "category": spec.category,
                            "terms_url": spec.terms_url,
                            "notice": spec.notice,
                        },
                    )
                )

    async def collect_once(self, *, force: bool = False) -> dict:
        await self.initialize()
        added, errors = 0, 0
        for spec in SOURCES:
            async with self.store.sessions.begin() as session:
                lock_id = int.from_bytes(hashlib.sha256(spec.key.encode()).digest()[:8], "big") & (
                    (1 << 63) - 1
                )
                if not await session.scalar(
                    text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": lock_id}
                ):
                    continue
                source = await session.get(Source, spec.key)
                now = utcnow()
                if not source.enabled or (
                    not force
                    and source.last_attempt
                    and source.last_attempt > now - timedelta(seconds=self.interval)
                ):
                    continue
                source.last_attempt = now
                try:
                    items = await self.fetcher(spec)
                except Exception as error:
                    source.last_error = type(error).__name__[:100]
                    errors += 1
                    logger.warning("source_unavailable:%s:%s", spec.key, type(error).__name__)
                    continue
                source.last_success, source.last_error = now, None
                for item in items:
                    if item.published_at > now + timedelta(
                        minutes=5
                    ) or item.published_at < now - timedelta(days=90):
                        continue
                    content = {
                        "full_text": item.full_text,
                        "image_url": item.image_url,
                        "image_credit": item.image_credit,
                    }
                    article_id = await session.scalar(
                        insert(Article)
                        .values(
                            source_key=spec.key,
                            source_name=spec.name,
                            title=item.title,
                            summary=item.summary,
                            url=item.url,
                            fingerprint=item.fingerprint,
                            published_at=item.published_at,
                            fetched_at=item.fetched_at,
                            category=item.category,
                            **content,
                        )
                        .on_conflict_do_nothing()
                        .returning(Article.id)
                    )
                    if article_id:
                        added += 1
                    else:
                        # Title or URL collisions from other articles cannot update this one.
                        await session.execute(
                            update(Article)
                            .where(
                                Article.source_key == spec.key,
                                Article.url == item.url,
                                or_(
                                    Article.full_text.is_distinct_from(item.full_text),
                                    Article.image_url.is_distinct_from(item.image_url),
                                    Article.image_credit.is_distinct_from(item.image_credit),
                                ),
                            )
                            .values(**content)
                        )
        await self.cleanup()
        logger.info("ingest_completed:added=%s,errors=%s", added, errors)
        return {"added": added, "errors": errors}

    async def cleanup(self) -> None:
        now = utcnow()
        async with self.store.sessions.begin() as session:
            await session.execute(delete(Conversation).where(Conversation.expires_at < now))
            await session.execute(
                delete(Delivery).where(
                    Delivery.created_at < now - timedelta(days=90),
                    Delivery.status.notin_(("pending", "sending")),
                )
            )
            await session.execute(delete(Audit).where(Audit.created_at < now - timedelta(days=180)))
            await session.execute(
                update(Article)
                .where(Article.published_at < now - timedelta(days=90))
                .values(summary="", full_text=None, image_url=None, image_credit=None)
            )
            await session.execute(
                delete(Article).where(
                    Article.published_at < now - timedelta(days=90),
                    ~Article.id.in_(select(Favorite.article_id)),
                )
            )
