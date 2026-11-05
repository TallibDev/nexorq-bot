import asyncio
import hashlib
import json
import os
import re
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import case, delete, false, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import async_sessionmaker

from nexorq.domain.geography import CONTINENTS, country_continent
from nexorq.domain.models import (
    Article,
    Audit,
    Conversation,
    Deletion,
    Delivery,
    Favorite,
    Receipt,
    Source,
    SystemState,
    User,
    utcnow,
)
from nexorq.news.feeds import COUNTRY_BY_SOURCE

TOPICS = {
    "world": "Мир",
    "country": "Моя страна",
    "economy": "Экономика",
    "business": "Бизнес",
    "technology": "Технологии",
    "ai": "ИИ",
    "science": "Наука",
    "crypto": "Криптовалюты",
}
TIME_FIELDS = {"morning_time", "evening_time", "quiet_start", "quiet_end"}
BOOL_FIELDS = {
    "timezone_confirmed",
    "morning_enabled",
    "evening_enabled",
    "urgent_enabled",
    "quiet_enabled",
    "onboarding_complete",
}
EDITABLE = (
    TIME_FIELDS
    | BOOL_FIELDS
    | {
        "timezone",
        "region",
        "topics",
        "notify_topics",
        "keywords",
        "urgent_limit",
        "continent",
        "country_code",
        "language",
    }
)


def canonical_topic(key: str) -> str:
    # Older profiles used the same slot for Ukraine only.
    return "country" if key == "ukraine" else key


def profile_country(user: User) -> str | None:
    return user.country_code or ("UA" if user.region == "ua" else None)


def _country_filter(country: str | None):
    if country is None:
        return false()
    sources = [key for key, code in COUNTRY_BY_SOURCE.items() if code == country]
    matches = Article.source_key.in_(sources)
    return or_(matches, Article.category == "ukraine") if country == "UA" else matches


def validate_changes(changes: dict) -> dict:
    if not changes.keys() <= EDITABLE:
        raise ValueError("Неизвестная настройка")
    result = dict(changes)
    for key, value in result.items():
        if key in TIME_FIELDS and (
            not isinstance(value, str)
            or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value)
        ):
            raise ValueError("Время: ЧЧ:ММ, например 08:00")
        if key in BOOL_FIELDS and not isinstance(value, bool):
            raise ValueError("Ожидалось включение или отключение")
        if key == "timezone":
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError, TypeError):
                raise ValueError("Укажите часовой пояс IANA, например Europe/Kyiv") from None
        if key == "region" and value not in ("world", "ua"):
            raise ValueError("Регион: world или ua")
        if key == "continent" and (not isinstance(value, str) or value not in CONTINENTS):
            raise ValueError("Выберите континент")
        if key == "country_code" and (not isinstance(value, str) or not country_continent(value)):
            raise ValueError("Выберите страну")
        if key == "language" and value not in ("ru", "uk", "en"):
            raise ValueError("Выберите язык")
        if key in ("topics", "notify_topics"):
            if not isinstance(value, list) or any(
                not isinstance(t, str) or canonical_topic(t) not in TOPICS for t in value
            ):
                raise ValueError("Выберите категории из списка")
            result[key] = list(dict.fromkeys(canonical_topic(topic) for topic in value))
        if key == "keywords":
            if (
                not isinstance(value, list)
                or len(value) > 10
                or any(not isinstance(k, str) or not 2 <= len(k.strip()) <= 60 for k in value)
            ):
                raise ValueError("До 10 ключевых слов, каждое от 2 до 60 символов")
            result[key] = list(dict.fromkeys(k.strip().casefold() for k in value))
        if key == "urgent_limit" and (type(value) is not int or not 1 <= value <= 5):
            raise ValueError("Лимит срочных: от 1 до 5 в сутки")
    return result


def matches_article(user: User, article: Article, *, notifications: bool = False) -> bool:
    topics = {
        canonical_topic(key) for key in (user.notify_topics if notifications else user.topics)
    }
    country = profile_country(user)
    article_country = (
        "UA" if article.category == "ukraine" else COUNTRY_BY_SOURCE.get(article.source_key)
    )
    content = f"{article.title} {article.summary}".casefold()
    return (
        article.category in topics - {"country"}
        or ("country" in topics and country is not None and country == article_country)
        or any(k in content for k in user.keywords)
    )


def personal_filter(user: User):
    topics = {canonical_topic(key) for key in user.topics}
    conditions = [Article.category.in_(topics - {"country"})]
    if "country" in topics:
        conditions.append(_country_filter(profile_country(user)))
    for word in user.keywords:
        conditions.append(
            func.lower(Article.title + " " + Article.summary).contains(word, autoescape=True)
        )
    return or_(*conditions) if conditions else false()


async def cancel_pending(session, user_id: int) -> None:
    cancelled = list(
        (
            await session.scalars(
                update(Delivery)
                .where(Delivery.user_id == user_id, Delivery.status == "pending")
                .values(status="cancelled")
                .returning(Delivery.id)
            )
        ).all()
    )
    if cancelled:
        await session.execute(delete(Receipt).where(Receipt.delivery_id.in_(cancelled)))


class Store:
    def __init__(self, sessions: async_sessionmaker, deletion_journal: Path | None = None):
        self.sessions = sessions
        self.deletion_journal = deletion_journal

    async def ensure_user(self, user_id: int, chat_id: int, *, language: str = "ru") -> User:
        if user_id <= 0 or user_id != chat_id:
            raise ValueError("Используйте личный чат с ботом")
        validate_changes({"language": language})
        async with self.sessions.begin() as session:
            await session.execute(
                insert(User)
                .values(telegram_id=user_id, chat_id=chat_id, language=language)
                .on_conflict_do_nothing()
            )
            user = await session.get(User, user_id)
            if user.blocked:
                user.blocked = False
            return user

    async def get_user(self, user_id: int) -> User | None:
        async with self.sessions() as session:
            return await session.get(User, user_id)

    async def update_user(self, user_id: int, **changes) -> User:
        changes = validate_changes(changes)
        async with self.sessions.begin() as session:
            user = await session.scalar(
                select(User).where(User.telegram_id == user_id).with_for_update()
            )
            if user is None:
                raise ValueError("Начните с /start")
            for key, value in changes.items():
                setattr(user, key, value)
            if user.country_code and country_continent(user.country_code) != user.continent:
                raise ValueError("Выберите страну на указанном континенте")
            if (
                user.morning_enabled or user.evening_enabled or user.urgent_enabled
            ) and not user.timezone_confirmed:
                raise ValueError("Сначала подтвердите часовой пояс в настройках")
            user.revision += 1
            await cancel_pending(session, user_id)
            return user

    async def toggle_topic(self, user_id: int, topic: str, *, notifications: bool = False) -> User:
        topic = canonical_topic(topic)
        if topic not in TOPICS:
            raise ValueError("Неизвестная категория")
        field = "notify_topics" if notifications else "topics"
        async with self.sessions.begin() as session:
            user = await session.scalar(
                select(User).where(User.telegram_id == user_id).with_for_update()
            )
            if user is None:
                raise ValueError("Начните с /start")
            topics = list(dict.fromkeys(canonical_topic(key) for key in getattr(user, field)))
            if topic in topics:
                topics.remove(topic)
            else:
                topics.append(topic)
            setattr(user, field, topics)
            user.revision += 1
            await cancel_pending(session, user_id)
            return user

    async def set_state(self, user_id: int, state: str, data: dict | None = None) -> None:
        async with self.sessions.begin() as session:
            await session.execute(
                insert(Conversation)
                .values(
                    user_id=user_id,
                    state=state,
                    data=data or {},
                    expires_at=utcnow() + timedelta(minutes=30),
                )
                .on_conflict_do_update(
                    index_elements=[Conversation.user_id],
                    set_={
                        "state": state,
                        "data": data or {},
                        "expires_at": utcnow() + timedelta(minutes=30),
                    },
                )
            )

    async def get_state(self, user_id: int) -> tuple[str, dict] | None:
        async with self.sessions.begin() as session:
            state = await session.get(Conversation, user_id)
            if state is None:
                return None
            if state.expires_at <= utcnow():
                await session.delete(state)
                return None
            return state.state, state.data

    async def clear_state(self, user_id: int) -> None:
        async with self.sessions.begin() as session:
            await session.execute(delete(Conversation).where(Conversation.user_id == user_id))

    async def list_articles(
        self,
        user_id: int,
        *,
        category: str | None = None,
        query: str | None = None,
        offset: int = 0,
        limit: int = 5,
        favorites: bool = False,
    ) -> list[Article]:
        async with self.sessions() as session:
            user = await session.get(User, user_id)
            if user is None:
                return []
            statement = select(Article)
            if favorites:
                statement = statement.join(Favorite).where(Favorite.user_id == user_id)
            elif category is None:
                statement = statement.where(personal_filter(user))
            if category:
                category = canonical_topic(category)
                if category not in TOPICS:
                    raise ValueError("Неизвестная категория")
                statement = statement.where(
                    _country_filter(profile_country(user))
                    if category == "country"
                    else Article.category == category
                )
            if query:
                if not 2 <= len(query.strip()) <= 100:
                    raise ValueError("Поисковый запрос: от 2 до 100 символов")
                statement = statement.where(
                    func.lower(Article.title + " " + Article.summary).contains(
                        query.strip().lower(), autoescape=True
                    )
                )
            statement = (
                statement.where(Article.published_at >= utcnow() - timedelta(days=90))
                if not favorites
                else statement
            )
            if user.region == "ua" and not favorites:
                statement = statement.order_by(case((_country_filter("UA"), 0), else_=1))
            statement = (
                statement.order_by(Article.published_at.desc(), Article.id.desc())
                .offset(max(0, min(offset, 10000)))
                .limit(max(1, min(limit, 20)))
            )
            return list((await session.scalars(statement)).all())

    async def get_article(self, article_id: int) -> Article | None:
        async with self.sessions() as session:
            return await session.get(Article, article_id)

    async def toggle_favorite(self, user_id: int, article_id: int) -> bool:
        async with self.sessions.begin() as session:
            user = await session.scalar(
                select(User).where(User.telegram_id == user_id).with_for_update()
            )
            if user is None or await session.get(Article, article_id) is None:
                raise ValueError("Карточка устарела. Откройте свежую ленту")
            favorite = await session.get(Favorite, (user_id, article_id))
            if favorite:
                await session.delete(favorite)
                return False
            session.add(Favorite(user_id=user_id, article_id=article_id))
            return True

    async def is_favorite(self, user_id: int, article_id: int) -> bool:
        async with self.sessions() as session:
            return await session.get(Favorite, (user_id, article_id)) is not None

    async def export_user(self, user_id: int) -> dict:
        async with self.sessions() as session:
            user = await session.get(User, user_id)
            if user is None:
                raise ValueError("Профиль не найден")
            profile = {column.name: getattr(user, column.name) for column in User.__table__.columns}
            profile["created_at"] = user.created_at.isoformat()
            favorites = list(
                (await session.scalars(select(Favorite).where(Favorite.user_id == user_id))).all()
            )
            deliveries = list(
                (
                    await session.scalars(
                        select(Delivery).where(Delivery.user_id == user_id).order_by(Delivery.id)
                    )
                ).all()
            )
            return {
                "service": "NEXORQ",
                "exported_at": utcnow().isoformat(),
                "profile": profile,
                "favorites": [
                    {"article_id": f.article_id, "created_at": f.created_at.isoformat()}
                    for f in favorites
                ],
                "deliveries": [
                    {
                        "id": d.id,
                        "kind": d.kind,
                        "status": d.status,
                        "created_at": d.created_at.isoformat(),
                    }
                    for d in deliveries
                ],
            }

    async def delete_user(self, user_id: int) -> bool:
        async with self.sessions.begin() as session:
            user = await session.scalar(
                select(User).where(User.telegram_id == user_id).with_for_update()
            )
            if user is None:
                return False
            fingerprint = hashlib.sha256(str(user_id).encode()).hexdigest()
            if self.deletion_journal is not None:
                await asyncio.to_thread(self._append_deletion, fingerprint)
            await session.execute(
                insert(Deletion)
                .values(user_hash=fingerprint, deleted_at=utcnow())
                .on_conflict_do_update(
                    index_elements=[Deletion.user_hash], set_={"deleted_at": utcnow()}
                )
            )
            await session.delete(user)
            await session.execute(update(Audit).where(Audit.actor_id == user_id).values(actor_id=0))
            return True

    def _append_deletion(self, fingerprint: str) -> None:
        self.deletion_journal.parent.mkdir(parents=True, exist_ok=True)
        record = json.dumps({"user_hash": fingerprint, "deleted_at": utcnow().isoformat()})
        with self.deletion_journal.open("a", encoding="utf-8") as journal:
            journal.write(record + "\n")
            journal.flush()
            os.fsync(journal.fileno())

    async def stats(self) -> dict:
        async with self.sessions() as session:
            result = {}
            for key, model in (("users", User), ("articles", Article)):
                result[key] = await session.scalar(select(func.count()).select_from(model))
            for status in ("pending", "unknown", "sent"):
                result[status] = await session.scalar(
                    select(func.count()).select_from(Delivery).where(Delivery.status == status)
                )
            result["paused"] = await self.delivery_paused()
            return result

    async def list_sources(self) -> list[Source]:
        async with self.sessions() as session:
            return list((await session.scalars(select(Source).order_by(Source.name))).all())

    async def toggle_source(self, key: str, actor_id: int) -> bool:
        async with self.sessions.begin() as session:
            source = await session.scalar(select(Source).where(Source.key == key).with_for_update())
            if source is None:
                raise ValueError("Источник не найден")
            source.enabled = not source.enabled
            session.add(Audit(actor_id=actor_id, action="source_toggle", target=key))
            return source.enabled

    async def delivery_paused(self) -> bool:
        async with self.sessions() as session:
            state = await session.get(SystemState, "delivery")
            return bool(state and state.value.get("paused"))

    async def set_delivery_paused(self, paused: bool, actor_id: int) -> None:
        async with self.sessions.begin() as session:
            await session.execute(
                insert(SystemState)
                .values(key="delivery", value={"paused": paused})
                .on_conflict_do_update(
                    index_elements=[SystemState.key], set_={"value": {"paused": paused}}
                )
            )
            session.add(
                Audit(actor_id=actor_id, action="delivery_pause" if paused else "delivery_resume")
            )

    async def review_candidates(self, limit: int = 5) -> list[Article]:
        async with self.sessions() as session:
            return list(
                (
                    await session.scalars(
                        select(Article)
                        .where(
                            Article.urgent_approved.is_(False),
                            Article.published_at >= utcnow() - timedelta(hours=24),
                        )
                        .order_by(Article.published_at.desc())
                        .limit(min(limit, 20))
                    )
                ).all()
            )

    async def approve_urgent(self, article_id: int, actor_id: int) -> bool:
        async with self.sessions.begin() as session:
            article = await session.scalar(
                select(Article).where(Article.id == article_id).with_for_update()
            )
            if (
                article is None
                or article.urgent_approved
                or article.published_at < utcnow() - timedelta(hours=24)
            ):
                return False
            article.urgent_approved, article.urgent_at = True, utcnow()
            session.add(Audit(actor_id=actor_id, action="urgent_approve", target=str(article_id)))
            return True
