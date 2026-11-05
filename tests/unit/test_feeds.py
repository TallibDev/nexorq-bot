"""Feed fixtures exercise untrusted publisher data without network access."""

from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from importlib import import_module

import aiohttp
import pytest

NOW = datetime(2026, 11, 4, 12, tzinfo=UTC)


def feeds():
    return import_module("nexorq.news.feeds")


def source(**changes):
    spec = feeds().SourceSpec(
        key="fixture",
        name="Official fixture",
        url="https://news.example.com/feed",
        category="science",
        terms_url="https://news.example.com/terms",
        notice="Fixture text may be displayed with attribution.",
    )
    return replace(spec, **changes)


def rss_item(title="Example news", url="https://news.example.com/article", date=None):
    date = "Wed, 04 Nov 2026 10:00:00 GMT" if date is None else date
    return f"<item><title>{title}</title><link>{url}</link><pubDate>{date}</pubDate></item>"


def rss(*items):
    return ("<rss version='2.0'><channel>" + "".join(items) + "</channel></rss>").encode()


@pytest.mark.parametrize("suffix", ["a" * 2100, "новость" * 100])
def test_canonical_url_fits_persistent_article_limit_after_encoding(suffix):
    assert feeds().canonical_url("https://news.example.com/" + suffix) is None


def test_rss_cleans_markup_and_controls_and_normalizes_article_metadata():
    data = """<rss version="2.0"><channel><item>
    <title><![CDATA[  Economic <b>News</b> &amp; Facts\u202e  ]]></title>
    <description><![CDATA[<p>First&nbsp; paragraph.</p><script>hidden()</script>
    <p>Second</p>]]></description>
    <link>https://NEWS.example.com:443/article?utm_source=rss&amp;b=2&amp;a=1#details</link>
    <pubDate>Wed, 04 Nov 2026 12:00:00 +0200</pubDate>
    </item></channel></rss>""".encode()

    (item,) = feeds().parse_feed(data, source(), now=NOW)

    assert item.title == "Economic News & Facts"
    assert item.summary == "First paragraph. Second"
    assert item.url == "https://news.example.com/article?a=1&b=2"
    assert item.published_at == datetime(2026, 11, 4, 10, tzinfo=UTC)
    assert item.fetched_at == NOW
    assert item.source_key == "fixture"
    assert item.category == "science"
    assert item.fingerprint == sha256(b"economic news & facts").hexdigest()
    assert item.language == "original"


def test_atom_uses_alternate_link_and_published_time_over_updated_time():
    data = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
    <title>Atom headline</title>
    <summary type="html">&lt;p&gt;Brief &amp;amp; clear&lt;/p&gt;</summary>
    <link rel="self" href="https://news.example.com/api/entry"/>
    <link rel="alternate" href="/article?utm_campaign=feed"/>
    <published>2026-11-04T11:30:00+02:00</published>
    <updated>2026-11-04T12:00:00Z</updated>
    </entry></feed>"""

    (item,) = feeds().parse_feed(data, source(), now=NOW)

    assert item.url == "https://news.example.com/article"
    assert item.summary == "Brief & clear"
    assert item.published_at == datetime(2026, 11, 4, 9, 30, tzinfo=UTC)


def test_rss_accepts_dublin_core_timestamp_and_preserves_nested_text():
    data = b"""<rss xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><item>
    <title>Nested <b>headline</b></title><description><p>One.</p><p>Two.</p></description>
    <link>https://news.example.com/article</link><dc:date>2026-11-04T10:00:00Z</dc:date>
    </item></channel></rss>"""

    (item,) = feeds().parse_feed(data, source(), now=NOW)

    assert item.title == "Nested headline"
    assert item.summary == "One. Two."


@pytest.mark.parametrize(
    "data",
    [
        b"<rss><channel>",
        b"<html><body>Not an RSS feed</body></html>",
        b"<!DOCTYPE rss><rss><channel/></rss>",
        b"<!DOCTYPE rss [<!ENTITY x 'expanded'>]><rss><channel/></rss>",
        "<!DOCTYPE rss [<!ENTITY x 'expanded'>]><rss><channel/></rss>".encode("utf-16"),
        b"<!DOCTYPE rss SYSTEM 'file:///etc/passwd'><rss><channel/></rss>",
    ],
)
def test_unsafe_or_malformed_xml_is_rejected(data):
    with pytest.raises(feeds().FeedError):
        feeds().parse_feed(data, source(), now=NOW)


def test_parser_rejects_more_than_one_mebibyte():
    with pytest.raises(feeds().FeedError, match="size"):
        feeds().parse_feed(b" " * (1_048_576 + 1), source(), now=NOW)


def test_display_text_is_bounded_and_fingerprint_uses_full_normalized_title():
    long_title = "A" * 301
    data = rss(
        rss_item(long_title).replace(
            "</item>", "<description>" + "B" * 501 + "</description></item>"
        )
    )

    (item,) = feeds().parse_feed(data, source(), now=NOW)

    assert item.title == "A" * 299 + "…"
    assert item.summary == "B" * 499 + "…"
    assert item.fingerprint == sha256(b"a" * 301).hexdigest()


def test_title_only_source_does_not_republish_feed_description():
    data = rss(
        rss_item().replace("</item>", "<description>Restricted excerpt</description></item>")
    )

    (item,) = feeds().parse_feed(data, source(summary_limit=0), now=NOW)

    assert item.summary == ""


def test_full_content_is_not_used_as_a_summary():
    data = b"""<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
    <item><title>Headline</title><link>https://news.example.com/article</link>
    <pubDate>Wed, 04 Nov 2026 10:00:00 GMT</pubDate>
    <content:encoded><![CDATA[Full article body]]></content:encoded></item></channel></rss>"""

    (item,) = feeds().parse_feed(data, source(), now=NOW)

    assert item.summary == ""
    assert item.full_text is None


def nasa_article(body, *, description="Short excerpt", content_namespace=None):
    spec = next(spec for spec in feeds().SOURCES if spec.key == "nasa")
    namespace = content_namespace or "http://purl.org/rss/1.0/modules/content/"
    data = f"""<rss xmlns:content="{namespace}"><channel><item>
    <title>NASA release</title><link>https://www.nasa.gov/image-article/hubble-reveals-cosmic-mystery/</link>
    <pubDate>Wed, 04 Nov 2026 10:00:00 GMT</pubDate>
    <description><![CDATA[{description}]]></description>
    <content:encoded><![CDATA[{body}]]></content:encoded></item></channel></rss>""".encode()
    (item,) = feeds().parse_feed(data, spec, now=NOW)
    return item


def test_nasa_extracts_editorial_paragraphs_from_the_namespaced_article_body():
    item = nasa_article(
        """<nav><p>Top navigation</p></nav>
        <div class="wp-block-nasa-blocks-article-intro"><p>3 min read</p></div>
        <p>The <b>observatory</b> found new evidence &amp; shared the data.
        <iframe src="https://example.org"></p><p>Embed</p></iframe></p>
        <script>alert(1)</script>
        <div aria-hidden="true"><p>Invisible text</p></div>
        <blockquote class="twitter-tweet"><p>External social media quotation</p></blockquote>
        <h2>Results</h2><p>Scienti\u202efic context belongs here.</p>
        <ul><li>First result</li><li>Second result</li></ul>
        <div class="wp-block-nasa-blocks-related-articles"><p>Unrelated story</p></div>
        <p>-end-</p><p>Media office<br>contact@nasa.gov</p>"""
    )

    assert item.summary == "Short excerpt"
    assert item.full_text == (
        "The observatory found new evidence & shared the data.\n\nResults\n\n"
        "Scienti fic context belongs here.\n\nFirst result\n\nSecond result"
    )


def test_nasa_preserves_text_between_paragraphs_and_inside_containers():
    item = nasa_article(
        "<p>First paragraph.</p><div>Second <strong>paragraph</strong>."
        "<p>Third paragraph.</p>Fourth paragraph.</div><p>Fifth paragraph.</p>"
    )
    assert item.full_text == "\n\n".join(
        [
            "First paragraph.",
            "Second paragraph.",
            "Third paragraph.",
            "Fourth paragraph.",
            "Fifth paragraph.",
        ]
    )


@pytest.mark.parametrize(
    "body",
    [
        "<p>Excerpts only […]</p>",
        '<p>A teaser.</p><p><a class="more-link" href="/original">Continue reading</a></p>',
        '<p>A teaser.</p><a class="more-link" href="/original">Finish at the publisher</a>',
        '<p>A teaser.</p><p><a href="/original">Continue reading A Story</a></p>',
        "<p>An incomplete article ends midway through...</p>",
        "<p>© 2026 Independent Newsroom. Used with permission.</p><p>Third-party text.</p>",
        "<p>" + "x" * 24_001 + "</p>",
        "<p>Too many sections.</p>" * 81,
    ],
)
def test_nasa_falls_back_to_the_original_for_restricted_or_incomplete_body(body):
    item = nasa_article(body)
    assert item.summary == "Short excerpt"
    assert item.full_text is None


def test_nasa_ignores_an_encoded_element_in_an_unrecognized_namespace():
    item = nasa_article("<p>Unrecognized body.</p>", content_namespace="https://example.org")
    assert item.full_text is None


def test_nasa_retains_text_in_editorial_tables():
    item = nasa_article(
        "<p>The two readings differ.</p>"
        '<figure class="wp-block-table"><table><tr><td>Baseline</td><td>42</td></tr>'
        "</table></figure>"
    )
    assert item.full_text == "The two readings differ.\n\nBaseline\n\n42"


def test_nasa_uses_the_licensed_hubble_rendition_with_the_archive_credit():
    url = "https://www.nasa.gov/wp-content/uploads/2026/11/full-res-for-display-1.png?w=2048"
    credit = "NASA, ESA, Hubble Heritage–ESA/Hubble Collaboration, Alessandra Aloisi (STScI, ESA)"
    item = nasa_article(
        f'<div class="hds-media-wrapper"><figure><img src="{url}"></figure>'
        '<figcaption><div class="hds-caption-text">Picture of a dwarf galaxy.</div>'
        f'<div class="hds-credits">{credit}</div></figcaption></div>'
        "<p>New results reveal a mystery.</p><p><em>Image credit: "
        f"{credit}</em></p>"
    )

    assert item.image_url == "https://cdn.esahubble.org/archives/images/screen/heic0711a.jpg"
    assert item.image_credit == (
        "NASA, ESA, A. Aloisi (STScI/ESA), and The Hubble Heritage "
        "(STScI/AURA)-ESA/Hubble Collaboration"
    )
    assert item.full_text == "New results reveal a mystery."
    policy = import_module("nexorq.news.article_content")
    assert policy.valid_article_image_url(item.image_url)
    assert policy.article_image_license_url(item.image_url) == (
        "https://creativecommons.org/licenses/by/4.0/"
    )


@pytest.mark.parametrize(
    ("url", "credit"),
    [
        ("https://nasa.gov.evil.org/wp-content/uploads/2026/11/galaxy.jpg", "NASA"),
        ("https://127.0.0.1/wp-content/uploads/2026/11/galaxy.jpg", "NASA"),
        ("https://user@www.nasa.gov/wp-content/uploads/2026/11/galaxy.jpg", "NASA"),
        ("http://www.nasa.gov/wp-content/uploads/2026/11/galaxy.jpg", "NASA"),
        ("https://www.nasa.gov/wp-content/uploads/2026/11/../galaxy.jpg", "NASA"),
        ("https://www.nasa.gov/wp-content/uploads/2026/11/galaxy.svg", "NASA"),
        ("https://www.nasa.gov/wp-content/uploads/2026/11/galaxy.jpg?utm_source=x", "NASA"),
        ("https://www.nasa.gov/wp-content/uploads/2022/02/nasa_meatball_large.jpg", "NASA"),
        ("https://www.nasa.gov/wp-content/uploads/2026/11/galaxy.jpg", "NASA / Getty Images"),
        ("https://www.nasa.gov/wp-content/uploads/2026/11/galaxy.jpg", "© NASA"),
        ("https://www.nasa.gov/wp-content/uploads/2026/11/galaxy.jpg", ""),
    ],
)
def test_nasa_skips_photos_without_a_reviewed_url_and_credit(url, credit):
    item = nasa_article(
        f'<figure><img src="{url}"><figcaption>{credit}</figcaption></figure>'
        "<p>Mission results appeared today.</p>"
    )

    assert item.image_url is None
    assert item.image_credit is None


def test_nasa_accepts_a_credited_editorial_photo_after_an_uncleared_figure():
    url = "https://www.nasa.gov/wp-content/uploads/2026/11/spacecraft.jpg?w=1024"
    item = nasa_article(
        f'<figure><img src="{url}"><figcaption>© Vendor photo</figcaption></figure>'
        f'<figure><img src="{url}"><figcaption>At work in orbit. Credit: NASA</figcaption>'
        "</figure><p>The astronauts demonstrated a new instrument.</p>"
    )

    assert item.image_url == url
    assert item.image_credit == "NASA"
    assert item.full_text == "The astronauts demonstrated a new instrument."


@pytest.mark.parametrize(
    "date",
    ["", "not a date", "2026-11-04", "2026-11-04T10:00:00", "2026-11-04T12:00:01Z"],
)
def test_unknown_ambiguous_or_future_publication_times_are_skipped(date):
    assert feeds().parse_feed(rss(rss_item(date=date)), source(), now=NOW) == []


def test_now_is_utc_normalized_and_must_have_a_timezone():
    from datetime import timedelta, timezone

    eastern_now = datetime(2026, 11, 4, 14, tzinfo=timezone(timedelta(hours=2)))
    (item,) = feeds().parse_feed(rss(rss_item()), source(), now=eastern_now)
    assert item.fetched_at == NOW
    with pytest.raises(ValueError, match="timezone"):
        feeds().parse_feed(rss(rss_item()), source(), now=datetime(2026, 11, 4, 12))


def test_feed_deduplicates_canonical_urls_or_normalized_titles():
    data = rss(
        rss_item("Same TITLE", "https://news.example.com/one?utm_medium=rss"),
        rss_item("Other title", "https://news.example.com/one#part"),
        rss_item(" same &#160; title ", "https://news.example.com/two"),
        rss_item("Different title", "https://news.example.com/three"),
    )

    items = feeds().parse_feed(data, source(), now=NOW)

    assert [item.url for item in items] == [
        "https://news.example.com/one",
        "https://news.example.com/three",
    ]


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://example.com/a",
        "//example.com/a",
        "https://user:password@example.com/a",
        "https://localhost/a",
        "https://service.local/a",
        "https://service.internal/a",
        "http://127.0.0.1/a",
        "http://169.254.169.254/a",
        "http://[::1]/a",
        "https://8.8.8.8/a",
        "http://2130706433/a",
        "http://127.1/a",
        "https://example.com:8080/a",
        "https://example.com\\@localhost/a",
        "https://example.com/a\nInjected: x",
        "https://example.com/%0d%0aInjected",
        "https://%31%32%37.0.0.1/a",
        "https://example.com:not-a-port/a",
        "https://example.com:99999/a",
    ],
)
def test_canonical_url_rejects_unsafe_browser_targets(url):
    assert feeds().canonical_url(url) is None


def test_canonical_url_drops_tracking_and_fragment_but_preserves_article_query():
    assert (
        feeds().canonical_url(
            "HTTPS://EXAMPLE.COM:443/%7Earticle?utm_source=rss&id=42&fbclid=x#top"
        )
        == "https://example.com/~article?id=42"
    )


def test_feed_only_accepts_article_hosts_explicitly_allowed_for_its_source():
    data = rss(
        rss_item("External", "https://attacker.example.com/article"),
        rss_item("Subdomain", "https://news.example.com.attacker.com/article"),
        rss_item("Official partner", "https://science.example.com/article"),
        rss_item("Unsafe", "http://127.0.0.1/article"),
        rss_item("Official", "https://news.example.com/article"),
    )

    items = feeds().parse_feed(data, source(allowed_hosts=("science.example.com",)), now=NOW)

    assert [item.title for item in items] == ["Official partner", "Official"]


def test_topic_feed_only_labels_items_with_matching_publisher_category_metadata():
    data = rss(
        rss_item("Weather", "https://news.example.com/weather").replace(
            "</item>", "<category>Extreme Weather Events</category></item>"
        ),
        rss_item("Radio technology", "https://news.example.com/radio").replace(
            "</item>", "<category>Space Communications Technology</category></item>"
        ),
        rss_item("Untagged", "https://news.example.com/untagged"),
    )

    items = feeds().parse_feed(
        data,
        source(category="technology", required_category_terms=("technology", "technologies")),
        now=NOW,
    )

    assert [item.title for item in items] == ["Radio technology"]
    assert items[0].category == "technology"


def test_builtin_nasa_feeds_do_not_label_weather_as_technology():
    data = rss(
        rss_item("Weather", "https://www.nasa.gov/weather").replace(
            "</item>", "<category>Extreme Weather Events</category></item>"
        ),
        rss_item("Radio relay", "https://www.nasa.gov/radio").replace(
            "</item>", "<category>Space Communications Technology</category></item>"
        ),
    )
    nasa_sources = {spec.key: spec for spec in feeds().SOURCES if spec.key.startswith("nasa")}

    technology = feeds().parse_feed(data, nasa_sources["nasa_technology"], now=NOW)
    science = feeds().parse_feed(data, nasa_sources["nasa"], now=NOW)

    assert [item.title for item in technology] == ["Radio relay"]
    assert [item.title for item in science] == ["Weather", "Radio relay"]


def test_deeply_nested_xml_is_rejected_without_recursive_text_processing():
    data = (
        "<rss><channel><item><title>"
        + "<b>" * 200
        + "Deep"
        + "</b>" * 200
        + "</title></item></channel></rss>"
    ).encode()
    with pytest.raises(feeds().FeedError, match="depth"):
        feeds().parse_feed(data, source(), now=NOW)


def test_empty_titles_and_non_article_links_are_skipped():
    data = rss(rss_item(" "), rss_item(url="mailto:editor@example.com"), rss_item())
    assert len(feeds().parse_feed(data, source(), now=NOW)) == 1


class ResponseBody:
    def __init__(self, chunks):
        self.chunks = chunks

    async def iter_chunked(self, _size):
        for chunk in self.chunks:
            yield chunk


class Response:
    def __init__(self, url, chunks, *, status=200, content_length=None):
        self.url = url
        self.status = status
        self.headers = {} if content_length is None else {"Content-Length": str(content_length)}
        self.content_length = content_length
        self.content = ResponseBody(chunks)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False


class Session:
    """Only replace external HTTP; parser and fetch validation remain real."""

    def __init__(self, response=None, failure=None):
        self.response = response
        self.failure = failure

    def get(self, url, **kwargs):
        assert kwargs.get("allow_redirects") is False
        assert kwargs.get("auto_decompress") is False
        assert kwargs["headers"]["Accept-Encoding"] == "identity"
        timeout = kwargs.get("timeout")
        assert isinstance(timeout, aiohttp.ClientTimeout) and 0 < timeout.total <= 20
        if self.failure:
            raise self.failure
        assert url == self.response.url
        return self.response


@pytest.mark.asyncio
async def test_fetch_reads_a_builtin_feed_with_a_bounded_timeout_and_no_redirects():
    spec = feeds().SOURCES[0]
    data = rss(rss_item(url="https://www.federalreserve.gov/new-release"))
    session = Session(Response(spec.url, [data]))

    (item,) = await feeds().fetch_feed(spec, session=session)

    assert item.source_key == spec.key
    assert item.url == "https://www.federalreserve.gov/new-release"


@pytest.mark.asyncio
async def test_fetch_rejects_unregistered_urls_or_modified_source_rules_before_network():
    for spec in [source(), replace(feeds().SOURCES[0], allowed_hosts=("attacker.com",))]:
        with pytest.raises(feeds().FeedError, match="allowlist"):
            await feeds().fetch_feed(spec, session=Session())


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [301, 302, 307, 404, 500])
async def test_fetch_rejects_http_failures_and_redirects(status):
    spec = feeds().SOURCES[0]
    session = Session(Response(spec.url, [b"<rss/>"], status=status))
    with pytest.raises(feeds().FeedError, match="HTTP"):
        await feeds().fetch_feed(spec, session=session)


@pytest.mark.asyncio
@pytest.mark.parametrize("declared_size", [None, 1_048_577])
async def test_fetch_bounds_actual_and_declared_response_size(declared_size):
    spec = feeds().SOURCES[0]
    response = Response(spec.url, [b"x" * 600_000, b"x" * 500_000], content_length=declared_size)
    with pytest.raises(feeds().FeedError, match="size"):
        await feeds().fetch_feed(spec, session=Session(response))


@pytest.mark.asyncio
async def test_fetch_rejects_compressed_responses_before_decompressing_untrusted_data():
    spec = feeds().SOURCES[0]
    response = Response(spec.url, [b"compressed data"])
    response.headers["Content-Encoding"] = "gzip"
    with pytest.raises(feeds().FeedError, match="[Cc]ompressed"):
        await feeds().fetch_feed(spec, session=Session(response))


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [TimeoutError(), aiohttp.ClientConnectionError("offline")])
async def test_fetch_wraps_timeout_and_connection_errors_for_source_isolation(failure):
    with pytest.raises(feeds().FeedError, match="request"):
        await feeds().fetch_feed(feeds().SOURCES[0], session=Session(failure=failure))
