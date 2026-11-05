import importlib.util
from datetime import UTC, datetime

from nexorq.domain.models import Article


def test_article_card_is_bounded_plain_text_in_user_timezone():
    assert importlib.util.find_spec("nexorq.telegram") is not None, "Telegram UI is missing"
    from nexorq.telegram.render import render_article

    article = Article(
        id=1,
        source_key="fixture",
        source_name="<Source>\x00",
        title="<b>Headline</b>",
        summary="Long excerpt " * 600,
        url="https://example.org/news/one",
        fingerprint="a" * 64,
        published_at=datetime(2026, 11, 4, 12, 30, tzinfo=UTC),
        fetched_at=datetime(2026, 11, 4, 12, 30, tzinfo=UTC),
        category="world",
    )
    card = render_article(article, "Europe/Kyiv")
    details = render_article(article, "Europe/Kyiv", details=True)
    assert "<b>Headline</b>" in card
    assert "04.11.2026 14:30" in card
    assert "\x00" not in card
    assert len(card) < 1000
    assert len(details) < 1800
    assert len(details) > len(card)
    assert article.summary not in details


def test_original_links_accept_only_public_http_destinations():
    assert importlib.util.find_spec("nexorq.telegram") is not None, "Telegram UI is missing"
    from nexorq.telegram.render import safe_original_url

    assert safe_original_url("https://example.org/news?a=1") == "https://example.org/news?a=1"
    for url in (
        "javascript:alert(1)",
        "file:///C:/private.txt",
        "https://user:password@example.org/news",
        "https://127.0.0.1/news",
        "https://localhost/news",
        "https://example.org/\nnews",
    ):
        assert safe_original_url(url) is None
