"""Bounded RSS/Atom reads and authorized article content from official publishers."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html.parser import HTMLParser
from ipaddress import ip_address
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree
from xml.parsers import expat

import aiohttp

from nexorq.news.article_content import extract_nasa_content, normalize_text

MAX_FEED_BYTES = 1_048_576
_RSS_CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
_TITLE_LIMIT = 300
_SUMMARY_LIMIT = 500
_TIMEOUT = aiohttp.ClientTimeout(total=15, connect=5, sock_read=10)
_LOCAL_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".test", ".invalid")
_TRACKING_KEYS = frozenset({"fbclid", "gclid", "dclid", "mc_cid", "mc_eid", "_hsenc", "_hsmi"})
_HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
_BAD_ESCAPES = re.compile(r"%(?:0[0-9a-f]|1[0-9a-f]|7f|5c)", re.IGNORECASE)
_UNRESERVED_ESCAPE = re.compile(r"%([0-9a-fA-F]{2})")
_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")


class FeedError(Exception):
    """A feed is unavailable or fails the adapter's input restrictions."""


@dataclass(frozen=True)
class SourceSpec:
    key: str
    name: str
    url: str
    category: str
    terms_url: str
    notice: str
    allowed_hosts: tuple[str, ...] = ()
    summary_limit: int = _SUMMARY_LIMIT
    required_category_terms: tuple[str, ...] = ()
    country_code: str | None = None


@dataclass(frozen=True)
class NewsItem:
    source_key: str
    title: str
    summary: str
    url: str
    published_at: datetime
    fetched_at: datetime
    category: str
    fingerprint: str
    language: str = "original"
    full_text: str | None = None
    image_url: str | None = None
    image_credit: str | None = None


SOURCES: tuple[SourceSpec, ...] = (
    SourceSpec(
        key="federal_reserve",
        name="Federal Reserve Board",
        url="https://www.federalreserve.gov/feeds/press_all.xml",
        category="economy",
        terms_url="https://www.federalreserve.gov/disclaimer.htm",
        notice="Federal Reserve Board; public-domain Board text unless otherwise indicated. "
        "Source attribution and original link required; no logos or third-party media. "
        "Terms checked 2026-11-04.",
        country_code="US",
    ),
    SourceSpec(
        key="ecb",
        name="European Central Bank",
        url="https://www.ecb.europa.eu/rss/press.html",
        category="economy",
        terms_url="https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html",
        notice="European Central Bank; headline and original link only. Mixed feed includes "
        "authored documents, so excerpts are disabled. ECB information is freely available "
        "from its website; no endorsement implied. Terms checked 2026-11-04.",
        summary_limit=0,
    ),
    SourceSpec(
        key="nasa_technology",
        name="NASA Technology",
        url="https://www.nasa.gov/technology/feed/",
        category="technology",
        terms_url="https://www.nasa.gov/nasa-brand-center/images-and-media/",
        notice="NASA; factual feed material with NASA attribution and original link. "
        "Eligible full text and credited editorial photos are shown when available. "
        "Terms checked 2026-11-05.",
        allowed_hosts=("science.nasa.gov",),
        required_category_terms=("technology", "technologies"),
    ),
    SourceSpec(
        key="nasa",
        name="NASA",
        url="https://www.nasa.gov/news-release/feed/",
        category="science",
        terms_url="https://www.nasa.gov/nasa-brand-center/images-and-media/",
        notice="NASA; factual feed material with NASA attribution and original link. "
        "Eligible full text and credited editorial photos are shown when available. "
        "Terms checked 2026-11-05.",
        allowed_hosts=("science.nasa.gov",),
    ),
    SourceSpec(
        key="pravda_ua",
        name="Українська правда",
        url="https://www.pravda.com.ua/rss/view_news/",
        category="country",
        terms_url="https://www.pravda.com.ua/rules/",
        notice="Non-commercial headline and direct original link with publisher attribution. "
        "Terms checked 2026-11-05.",
        summary_limit=0,
        country_code="UA",
    ),
    SourceSpec(
        key="govuk_news",
        name="GOV.UK",
        url="https://www.gov.uk/search/news-and-communications.atom",
        category="country",
        terms_url="https://www.gov.uk/help/terms-conditions",
        notice="UK government announcements; headline and direct original link. "
        "Terms checked 2026-11-05.",
        summary_limit=0,
        country_code="GB",
    ),
    SourceSpec(
        key="canada_news",
        name="Government of Canada",
        url="https://api.io.canada.ca/io-server/gc/news/en/v2?sort=publishedDate&orderBy=desc"
        "&publishedDate%3E=2021-10-25&pick=100&format=atom&atomtitle=National%20News",
        category="country",
        terms_url="https://www.canada.ca/en/transparency/terms.html",
        notice="Canadian government announcements; headline and direct original link. "
        "Terms checked 2026-11-05.",
        allowed_hosts=("www.canada.ca",),
        summary_limit=0,
        country_code="CA",
    ),
)

COUNTRY_BY_SOURCE = {spec.key: spec.country_code for spec in SOURCES if spec.country_code}


def canonical_url(url: str) -> str | None:
    """Return a stable public HTTP(S) link, rejecting ambiguous browser targets."""
    if not isinstance(url, str) or len(url) > 4096:
        return None
    if "\\" in url or any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in url):
        return None
    url = url.strip()
    if _BAD_ESCAPES.search(url):
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            return None
        if parts.username is not None or parts.password is not None:
            return None
        host = parts.hostname.rstrip(".").encode("idna").decode("ascii").lower()
        if "." not in host or host.endswith(_LOCAL_SUFFIXES) or len(host) > 253:
            return None
        labels = host.split(".")
        if not all(_HOSTNAME.fullmatch(label) for label in labels) or labels[-1].isdigit():
            return None
        try:
            ip_address(host)
        except ValueError:
            pass
        else:
            return None
        scheme = parts.scheme.lower()
        if parts.port not in {None, 443 if scheme == "https" else 80}:
            return None
        query = parse_qsl(parts.query, keep_blank_values=True, max_num_fields=100)
    except (ValueError, UnicodeError):
        return None
    query = [
        (key, value)
        for key, value in query
        if not key.casefold().startswith("utm_") and key.casefold() not in _TRACKING_KEYS
    ]

    def unreserved(match: re.Match[str]) -> str:
        char = chr(int(match.group(1), 16))
        return char if char in _UNRESERVED else match.group(0).upper()

    path = quote(_UNRESERVED_ESCAPE.sub(unreserved, parts.path or "/"), safe="/%:@!$&'()*+,;=-._~")
    normalized = urlunsplit((scheme, host, path, urlencode(sorted(query)), ""))
    return normalized if len(normalized) <= 2048 else None


class _PlainText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self.hidden += 1
        elif not self.hidden and tag in {"p", "div", "br", "li", "hr"}:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1
        elif not self.hidden and tag in {"p", "div", "li"}:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def _clean_text(value: str) -> str:
    parser = _PlainText()
    parser.feed(value)
    parser.close()
    return normalize_text("".join(parser.parts))


def _local_name(node: ElementTree.Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


def _text(node: ElementTree.Element | None) -> str:
    if node is None or _local_name(node) in {"script", "style"}:
        return ""
    parts = [node.text or ""]
    for child in node:
        parts.extend((_text(child), child.tail or ""))
    return " ".join(parts)


def _child(node: ElementTree.Element, *names: str) -> ElementTree.Element | None:
    for name in names:
        for child in node:
            if _local_name(child) == name:
                return child
    return None


def _published(value: str) -> datetime | None:
    try:
        date = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        try:
            date = parsedate_to_datetime(value.strip())
        except (ValueError, TypeError, IndexError, OverflowError):
            return None
    if date.tzinfo is None or date.utcoffset() is None:
        return None
    try:
        return date.astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def _bounded(value: str, limit: int) -> str:
    if limit <= 0:
        return ""
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _reject_declaration(*_args: object) -> None:
    raise FeedError("XML DTD/entity declarations are not allowed")


def _xml(data: bytes) -> ElementTree.Element:
    if len(data) > MAX_FEED_BYTES:
        raise FeedError("Feed response exceeds size limit")
    # Expat sees declarations even in UTF-16; scanning raw bytes alone misses them.
    guard = expat.ParserCreate()
    guard.StartDoctypeDeclHandler = _reject_declaration
    guard.EntityDeclHandler = _reject_declaration
    guard.ExternalEntityRefHandler = _reject_declaration
    depth = 0

    def start(_name: str, _attrs: dict[str, str]) -> None:
        nonlocal depth
        depth += 1
        if depth > 64:
            raise FeedError("Feed XML depth exceeds limit")

    def end(_name: str) -> None:
        nonlocal depth
        depth -= 1

    guard.StartElementHandler = start
    guard.EndElementHandler = end
    try:
        guard.Parse(data, True)
        return ElementTree.fromstring(data)
    except (expat.ExpatError, ElementTree.ParseError) as exc:
        raise FeedError("Malformed feed XML") from exc


def parse_feed(data: bytes, spec: SourceSpec, now: datetime | None = None) -> list[NewsItem]:
    """Parse feed entries; skip undated, timezone-less, future or unsafe entries.

    The original publication timestamp is never replaced with collection time.
    A single UTC collection timestamp is shared by all returned entries.
    """
    fetched_at = datetime.now(UTC) if now is None else now
    if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
        raise ValueError("now must have a timezone")
    fetched_at = fetched_at.astimezone(UTC)
    root = _xml(data)
    name = _local_name(root)
    atom = name == "feed"
    if atom or name == "RDF":
        entries = [child for child in root if _local_name(child) == ("entry" if atom else "item")]
    elif name == "rss" and (channel := _child(root, "channel")) is not None:
        entries = [child for child in channel if _local_name(child) == "item"]
    else:
        raise FeedError("Unsupported feed XML root")
    allowed_hosts = {urlsplit(spec.url).hostname, *spec.allowed_hosts}
    items: list[NewsItem] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    nasa_content = not atom and spec in SOURCES and spec.key in {"nasa", "nasa_technology"}
    for entry in entries:
        if spec.required_category_terms:
            categories = [
                _clean_text(child.attrib.get("term", _text(child))).casefold()
                for child in entry
                if _local_name(child) == "category"
            ]
            if not any(
                term.casefold() in category
                for category in categories
                for term in spec.required_category_terms
            ):
                continue
        title = _clean_text(_text(_child(entry, "title")))
        if not title:
            continue
        if atom:
            links = [
                child.attrib.get("href", "")
                for child in entry
                if _local_name(child) == "link"
                and child.attrib.get("rel", "alternate") == "alternate"
            ]
            link = links[0] if links else ""
            publication = _child(entry, "published", "updated")
            description = _child(entry, "summary")
        else:
            link = _text(_child(entry, "link")).strip()
            publication = _child(entry, "pubDate", "date")
            description = _child(entry, "description")
        url = canonical_url(urljoin(spec.url, link)) if link else None
        if url is None or urlsplit(url).hostname not in allowed_hosts:
            continue
        published_at = _published(_text(publication))
        if published_at is None or published_at > fetched_at:
            continue
        fingerprint = sha256(title.casefold().encode("utf-8")).hexdigest()
        if url in seen_urls or fingerprint in seen_titles:
            continue
        seen_urls.add(url)
        seen_titles.add(fingerprint)
        summary = _clean_text(_text(description)) if spec.summary_limit > 0 else ""
        full_text, image_url, image_credit = None, None, None
        if (
            nasa_content
            and not urlsplit(url).path.startswith(("/apod/", "/image-article/apod-"))
            and not _text(_child(entry, "rights", "copyright")).strip()
            and (content := entry.find(_RSS_CONTENT)) is not None
            and not len(content)
        ):
            full_text, image_url, image_credit = extract_nasa_content(content.text or "")
        items.append(
            NewsItem(
                source_key=spec.key,
                title=_bounded(title, _TITLE_LIMIT),
                summary=_bounded(summary, min(_SUMMARY_LIMIT, spec.summary_limit)),
                url=url,
                published_at=published_at,
                fetched_at=fetched_at,
                category=spec.category,
                fingerprint=fingerprint,
                full_text=full_text,
                image_url=image_url,
                image_credit=image_credit,
            )
        )
    return items


async def fetch_feed(
    spec: SourceSpec, session: aiohttp.ClientSession | None = None
) -> list[NewsItem]:
    """Fetch an unchanged built-in source, leaving any caller-owned session open."""
    if spec not in SOURCES:
        raise FeedError("Feed source is not in the fixed allowlist")
    if session is None:
        async with aiohttp.ClientSession(trust_env=False) as owned_session:
            return await fetch_feed(spec, session=owned_session)
    try:
        async with session.get(
            spec.url,
            allow_redirects=False,
            auto_decompress=False,
            timeout=_TIMEOUT,
            headers={
                "User-Agent": "NEXORQ/0.1 RSS reader",
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
                "Accept-Encoding": "identity",
            },
        ) as response:
            if response.status != 200:
                raise FeedError(f"Feed HTTP status {response.status}")
            if response.headers.get("Content-Encoding", "").strip().lower() not in {"", "identity"}:
                raise FeedError("Compressed feed responses are not allowed")
            if response.content_length is not None and response.content_length > MAX_FEED_BYTES:
                raise FeedError("Feed response exceeds size limit")
            data = bytearray()
            async for chunk in response.content.iter_chunked(16_384):
                if len(data) + len(chunk) > MAX_FEED_BYTES:
                    raise FeedError("Feed response exceeds size limit")
                data.extend(chunk)
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise FeedError("Feed request failed") from exc
    return parse_feed(bytes(data), spec)
