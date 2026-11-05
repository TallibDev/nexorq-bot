import ipaddress
from datetime import UTC
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from nexorq.domain.geography import CONTINENTS, country_name
from nexorq.domain.models import Article, User
from nexorq.domain.store import TOPICS, canonical_topic, profile_country
from nexorq.news.feeds import COUNTRY_BY_SOURCE
from nexorq.telegram.i18n import LANGUAGES, tr


def short_text(value: str, limit: int) -> str:
    text = " ".join("".join(char for char in value if ord(char) >= 32 or char == "\n").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def safe_original_url(value: str) -> str | None:
    if len(value) > 2048 or any(ord(char) <= 32 for char in value):
        return None
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        if (
            parsed.scheme not in ("https", "http")
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or host.endswith((".localhost", ".local"))
        ):
            return None
        _ = parsed.port
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            if "." not in host:
                return None
    except ValueError:
        return None
    return value


def article_metadata(article: Article, timezone: str) -> str:
    try:
        zone = ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError):
        zone = UTC
    published = article.published_at
    if published.tzinfo is None:
        published = published.replace(tzinfo=UTC)
    stamp = published.astimezone(zone).strftime("%d.%m.%Y %H:%M %Z")
    return f"{short_text(article.source_name, 150)} · {stamp}"


def render_article(
    article: Article, timezone: str, *, details: bool = False, language: str = "ru"
) -> str:
    heading = article_metadata(article, timezone)
    category = article_topic(article, language)
    title = short_text(article.title, 300)
    excerpt = short_text(article.summary or "", 900 if details else 280)
    parts = [heading, category, "", title]
    if excerpt:
        parts.extend(("", excerpt))
    if details:
        parts.extend(
            ("", tr(language, "Короткий анонс источника. Полная статья — по кнопке «Оригинал»."))
        )
    return "\n".join(parts)


def topic_label(key: str, language: str, country: str | None = None) -> str:
    if key == "country" and country:
        return country_name(country, language)
    return tr(language, TOPICS.get(key, "Новости"))


def article_topic(article: Article, language: str) -> str:
    country = "UA" if article.category == "ukraine" else COUNTRY_BY_SOURCE.get(article.source_key)
    return topic_label(canonical_topic(article.category), language, country)


def selected_topics(values: list[str], language: str = "ru", country: str | None = None) -> str:
    topics = dict.fromkeys(canonical_topic(key) for key in values)
    return ", ".join(topic_label(key, language, country) for key in topics if key in TOPICS) or tr(
        language, "не выбраны"
    )


def on_off(value: bool, language: str = "ru") -> str:
    return tr(language, "вкл." if value else "выкл.")


def render_preferences(user: User, language: str = "ru") -> str:
    region = tr(language, "Украина в приоритете" if user.region == "ua" else "Весь мир")
    if user.country_code and user.continent in CONTINENTS:
        continent = CONTINENTS[user.continent].get(language, CONTINENTS[user.continent]["en"])
        region = f"{continent} · {country_name(user.country_code, language)}"
    confirmation = "" if user.timezone_confirmed else tr(language, " · нужно подтвердить")
    morning = tr(
        language,
        "Утро {time}: {state}",
        time=user.morning_time,
        state=on_off(user.morning_enabled, language),
    )
    evening = tr(
        language,
        "Вечер {time}: {state}",
        time=user.evening_time,
        state=on_off(user.evening_enabled, language),
    )
    return "\n".join(
        [
            tr(language, "Часовой пояс: {timezone}", timezone=user.timezone) + confirmation,
            tr(language, "Регион: {region}", region=region),
            tr(language, "Язык: {name}", name=LANGUAGES[language]),
            tr(
                language,
                "Темы ленты: {topics}",
                topics=selected_topics(user.topics, language, profile_country(user)),
            ),
            tr(
                language,
                "Ключевые слова: {keywords}",
                keywords=", ".join(user.keywords) or tr(language, "нет"),
            ),
            f"{morning} · {evening}",
            tr(language, "Срочные: {state}", state=on_off(user.urgent_enabled, language)),
        ]
    )
