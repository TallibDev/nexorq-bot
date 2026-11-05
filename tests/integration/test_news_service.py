from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from nexorq.domain.models import Article, Favorite, User
from nexorq.news.feeds import NewsItem
from nexorq.news.service import NewsService

pytestmark = pytest.mark.integration


async def test_repeat_ingestion_deduplicates_and_source_failure_is_isolated(mvp_store):
    now = datetime.now(UTC)

    async def fetcher(spec):
        if spec.key == "ecb":
            raise OSError("sensitive synthetic network error")
        return [
            NewsItem(
                source_key=spec.key,
                title="Same confirmed announcement",
                summary="",
                url="https://www.nasa.gov/news/synthetic-fixture",
                published_at=now,
                fetched_at=now,
                category=spec.category,
                fingerprint="a" * 64,
            )
        ]

    service = NewsService(mvp_store, fetcher=fetcher)
    result = await service.collect_once(force=True)
    assert result["added"] == 1 and result["errors"] == 1
    result = await service.collect_once(force=True)
    assert result["added"] == 0
    assert (await mvp_store.stats())["articles"] == 1
    sources = await mvp_store.list_sources()
    assert next(s for s in sources if s.key == "ecb").last_error == "OSError"


async def test_repeat_ingestion_updates_only_the_exact_article_from_the_same_source(mvp_store):
    now = datetime.now(UTC)
    original = NewsItem(
        source_key="nasa",
        title="A scientific discovery",
        summary="A short summary",
        url="https://www.nasa.gov/news/discovery",
        published_at=now,
        fetched_at=now,
        category="science",
        fingerprint="a" * 64,
    )
    entries = {"nasa": [original]}

    async def fetcher(spec):
        return entries.get(spec.key, [])

    service = NewsService(mvp_store, fetcher=fetcher)
    assert (await service.collect_once(force=True))["added"] == 1
    async with mvp_store.sessions() as session:
        canonical = await session.scalar(select(Article))
        assert canonical.full_text is None and canonical.image_url is None

    rich = replace(
        original,
        full_text="First paragraph.\n\nSecond paragraph.",
        image_url="https://www.nasa.gov/wp-content/uploads/2026/11/spacecraft.jpg?w=1024",
        image_credit="NASA",
    )
    entries.update(
        nasa=[replace(rich, url=original.url + "/different")],
        nasa_technology=[replace(rich, source_key="nasa_technology", category="technology")],
    )
    assert (await service.collect_once(force=True))["added"] == 0
    unchanged = await mvp_store.get_article(canonical.id)
    assert unchanged.full_text is None and unchanged.image_url is None

    entries["nasa"] = [rich]
    assert (await service.collect_once(force=True))["added"] == 0
    backfilled = await mvp_store.get_article(canonical.id)
    assert backfilled.full_text == rich.full_text
    assert backfilled.image_url == rich.image_url
    assert backfilled.image_credit == rich.image_credit
    assert backfilled.source_key == "nasa"
    assert (await mvp_store.stats())["articles"] == 1

    entries["nasa"] = [original]
    await service.collect_once(force=True)
    refreshed = await mvp_store.get_article(canonical.id)
    assert refreshed.full_text is None and refreshed.image_url is None
    assert refreshed.image_credit is None


async def test_article_retention_clears_favorited_article_content_after_90_days(mvp_store):
    service = NewsService(mvp_store)
    await service.initialize()
    now = datetime.now(UTC)
    async with mvp_store.sessions.begin() as session:
        session.add(User(telegram_id=200, chat_id=200))
        stale = Article(
            source_key="nasa",
            source_name="NASA",
            title="Old discovery",
            summary="A short summary",
            url="https://www.nasa.gov/news/stale",
            published_at=now - timedelta(days=91),
            fetched_at=now - timedelta(days=91),
            category="science",
            fingerprint="b" * 64,
        )
        session.add(stale)
        await session.flush()
        stale.full_text = "Old article body."
        stale.image_url = "https://www.nasa.gov/wp-content/uploads/2026/07/stale.jpg"
        stale.image_credit = "NASA"
        session.add(Favorite(user_id=200, article_id=stale.id))

    await service.cleanup()

    retained = await mvp_store.get_article(stale.id)
    assert retained.summary == ""
    assert retained.full_text is None and retained.image_url is None
    assert retained.image_credit is None
    assert await mvp_store.is_favorite(200, stale.id)
