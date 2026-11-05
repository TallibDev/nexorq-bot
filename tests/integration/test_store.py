from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from nexorq.domain.models import Article, Audit, Source

pytestmark = pytest.mark.integration


async def seed_article(store, *, suffix="one", category="economy", source_key="fixture"):
    async with store.sessions.begin() as session:
        if await session.get(Source, source_key) is None:
            session.add(
                Source(
                    key=source_key, name="Fixture", url="https://example.org/rss", category=category
                )
            )
            await session.flush()
        article = Article(
            source_key=source_key,
            source_name="Fixture",
            title="Economy " + suffix,
            summary="A short permitted announcement",
            url=f"https://example.org/{suffix}",
            fingerprint=(suffix * 64)[:64],
            category=category,
            published_at=datetime.now(UTC),
            fetched_at=datetime.now(UTC),
        )
        session.add(article)
        await session.flush()
        return article.id


async def test_profile_preferences_and_state_survive_new_store_instance(mvp_store):
    from nexorq.domain.store import Store

    user = await mvp_store.ensure_user(81000001, 81000001)
    assert not user.morning_enabled and not user.timezone_confirmed
    await mvp_store.update_user(
        user.telegram_id,
        timezone="Europe/Kyiv",
        timezone_confirmed=True,
        morning_enabled=True,
        keywords=["inflation"],
    )
    await mvp_store.set_state(user.telegram_id, "keywords", {"screen": "interests"})
    fresh_store = Store(mvp_store.sessions)
    restored = await fresh_store.ensure_user(user.telegram_id, user.chat_id)
    assert restored.morning_enabled and restored.keywords == ["inflation"]
    assert await fresh_store.get_state(user.telegram_id) == ("keywords", {"screen": "interests"})
    await fresh_store.clear_state(user.telegram_id)
    assert await fresh_store.get_state(user.telegram_id) is None
    with pytest.raises(ValueError):
        await fresh_store.update_user(user.telegram_id, timezone="not/a/timezone")
    with pytest.raises(ValueError):
        await fresh_store.update_user(user.telegram_id, morning_time="25:01")


async def test_personal_feed_favorites_export_and_deletion_are_owner_scoped(mvp_store):
    first, second = 81000002, 81000003
    await mvp_store.ensure_user(first, first)
    await mvp_store.ensure_user(second, second)
    article_id = await seed_article(mvp_store)
    await mvp_store.update_user(first, topics=["economy"])
    await mvp_store.update_user(second, topics=["science"])
    assert [a.id for a in await mvp_store.list_articles(first)] == [article_id]
    assert await mvp_store.list_articles(second) == []
    assert await mvp_store.toggle_favorite(first, article_id)
    assert not await mvp_store.is_favorite(second, article_id)
    export = await mvp_store.export_user(first)
    assert export["profile"]["telegram_id"] == first
    assert export["favorites"][0]["article_id"] == article_id
    async with mvp_store.sessions.begin() as session:
        session.add(Audit(actor_id=first, action="fixture_action", target="fixture_source"))
    await mvp_store.delete_user(first)
    assert await mvp_store.get_user(first) is None
    assert (await mvp_store.get_user(second)).telegram_id == second
    assert await mvp_store.get_article(article_id) is not None
    async with mvp_store.sessions() as session:
        assert (await session.scalar(select(Audit))).actor_id == 0


async def test_country_topic_follows_country_in_feed_and_notifications(mvp_store):
    from nexorq.domain.store import matches_article

    user_id = 81000004
    await mvp_store.ensure_user(user_id, user_id)
    await mvp_store.update_user(user_id, topics=["ukraine"], notify_topics=["ukraine"], region="ua")
    ukraine = await seed_article(mvp_store, suffix="ua", category="country", source_key="pravda_ua")
    canada = await seed_article(
        mvp_store, suffix="ca", category="country", source_key="canada_news"
    )
    await seed_article(mvp_store, suffix="world")
    assert [a.id for a in await mvp_store.list_articles(user_id)] == [ukraine]
    user = await mvp_store.update_user(user_id, continent="NA", country_code="CA", region="world")
    assert [a.id for a in await mvp_store.list_articles(user_id)] == [canada]
    (article,) = await mvp_store.list_articles(user_id, category="country")
    assert article.id == canada and matches_article(user, article, notifications=True)
    assert not matches_article(user, await mvp_store.get_article(ukraine), notifications=True)
