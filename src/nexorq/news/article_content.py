"""Extract reusable text and one credited editorial image from NASA's feed HTML."""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlsplit

_MAX_HTML = 128_000
_MAX_TEXT = 24_000
_MAX_BLOCKS = 80
_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_PARAGRAPHS = frozenset("blockquote dd dt h1 h2 h3 h4 h5 h6 li p pre td th".split())
_CLOSE_PARAGRAPH = _PARAGRAPHS | {"div", "figure", "ol", "ul", "table"}
_TEXT_SEPARATORS = _PARAGRAPHS | {"div", "br", "hr"}
_CONTAINERS = frozenset(
    "article div dl figure main ol section table tbody tfoot thead tr ul".split()
)
_EXCLUDED_TAGS = frozenset(
    "address aside audio button canvas dialog embed footer form head header iframe nav "
    "noembed noframes noscript object script select style svg template textarea video xmp".split()
)
_EXCLUDED_CLASSES = frozenset(
    {
        "hidden",
        "social-share",
        "wp-block-embed",
        "twitter-tweet",
        "instagram-media",
        "tiktok-embed",
        "fb-post",
        "wp-block-smd-block-next-prev",
    }
    | {
        "wp-block-nasa-blocks-" + name
        for name in (
            "about-the-author",
            "article-intro",
            "content-lists",
            "credits-and-details",
            "file-list",
            "hdsnav",
            "related-articles",
            "related-link",
            "secondary-navigation",
            "topic-cards",
            "video",
        )
    }
)
_HIDDEN_STYLE = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", re.I)
_RESTRICTED = re.compile(
    r"©|\(c\)\s*\d{4}|\ball rights reserved\b|\b(?:copyrighted|copyright\s*(?:[:©]|\d{4}|"
    r"protected|holder))|\b(?:used|reprinted|reproduced|republished|published) (?:here )?with "
    r"permission\b|\boriginally published (?:by|in|on)\b",
    re.I,
)
_FOOTER = re.compile(
    r"^(?:[-–—]\s*end\s*[-–—]|(?:press|media) contacts?\b|for media inquiries\b)", re.I
)
_CREDIT_LABEL = re.compile(r"\b(?:(?:image|photo|illustration)\s+)?credits?:\s*", re.I)
_TEASER = re.compile(
    r"(?:continue reading|read (?:more|the full (?:article|story)))[.›»→… ]*\Z", re.I
)
_TEASER_LINK = re.compile(r"^(?:continue reading|read (?:more|the full (?:article|story)))\b", re.I)
_MARK = re.compile(
    r"(?:^|[^a-z])(?:logo|meatball|insignia|seal|icon|avatar|badge|worm|wordmark|favicon|"
    r"thumbnail|placeholder)(?:[^a-z]|$)",
    re.I,
)
_FILENAME = r"[A-Za-z0-9][A-Za-z0-9._~-]{0,239}\.(?:jpe?g|png)"
_WP_UPLOAD = re.compile(rf"/wp-content/uploads/20\d{{2}}/(?:0[1-9]|1[0-2])/{_FILENAME}", re.I)
_LIBRARY_IMAGE = re.compile(
    r"/image/([a-z0-9][a-z0-9_-]{0,99})/\1~(?:large|medium)\.(?:jpe?g|png)", re.I
)
_EO_IMAGE = re.compile(
    rf"/dynamicimage/assets/science/esd/eo/images/(?:iotd/20\d{{2}}/[-a-z0-9,']{{1,150}}|"
    rf"imagerecords/\d{{1,8}}/\d{{1,8}})/{_FILENAME}",
    re.I,
)
_IMAGE_PATHS = {
    "www.nasa.gov": _WP_UPLOAD,
    "science.nasa.gov": _WP_UPLOAD,
    "images-assets.nasa.gov": _LIBRARY_IMAGE,
    "assets.science.nasa.gov": _EO_IMAGE,
}
# Confirmed NASA image and its ESA/Hubble CC BY 4.0 rendition.
# https://esahubble.org/images/heic0711a/
_NASA_JOINT_IMAGE = "https://www.nasa.gov/wp-content/uploads/2026/11/full-res-for-display-1.png"
_NASA_JOINT_CREDIT = (
    "NASA, ESA, Hubble Heritage–ESA/Hubble Collaboration, Alessandra Aloisi (STScI, ESA)"
)
_JOINT_IMAGE = "https://cdn.esahubble.org/archives/images/screen/heic0711a.jpg"
_JOINT_CREDIT = (
    "NASA, ESA, A. Aloisi (STScI/ESA), and The Hubble Heritage "
    "(STScI/AURA)-ESA/Hubble Collaboration"
)
_NASA_CREDITS = frozenset(
    {
        "NASA",
        "NASA/Alberto Bertolin",
        "NASA/Bill Ingalls",
        "NASA/Carla Thomas",
        "NASA/Ryan Hill",
        "NASA/Ryan Kline",
        "NASA Earth Observatory/Michala Garrison",
        "NASA Earth Observatory/Lauren Dauphin",
    }
)


def valid_article_image_url(url: str) -> bool:
    """Validate a stored editorial photo URL before handing it to Telegram."""
    if url == _JOINT_IMAGE:
        return True
    if not isinstance(url, str) or len(url) > 2048 or not re.fullmatch(r"[\x21-\x7e]+", url):
        return False
    try:
        parts = urlsplit(url)
        path = _IMAGE_PATHS.get(parts.netloc)
        pairs = parse_qsl(parts.query, strict_parsing=True, max_num_fields=4)
    except ValueError:
        return False
    if (
        parts.scheme != "https"
        or path is None
        or not path.fullmatch(parts.path)
        or _MARK.search(parts.path)
        or "#" in url
        or len(dict(pairs)) != len(pairs)
    ):
        return False
    return all(
        (key in {"w", "h"} and re.fullmatch(r"[1-9][0-9]{0,3}", value) and int(value) <= 4096)
        or (key, value) in {("fit", "clip"), ("crop", "faces,focalpoint")}
        for key, value in pairs
    )


def article_image_license_url(url: str) -> str | None:
    """Return the Creative Commons license for the reviewed joint release."""
    if url == _JOINT_IMAGE:
        return "https://creativecommons.org/licenses/by/4.0/"
    return None


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = "".join(
        " " if unicodedata.category(char) in {"Cc", "Cf", "Cs"} else char for char in text
    )
    return " ".join(text.split())


@dataclass
class _Element:
    tag: str
    attrs: dict[str, str]
    children: list["_Element | str"] = field(default_factory=list)

    def classes(self) -> set[str]:
        return set(self.attrs.get("class", "").casefold().split())

    def excluded(self) -> bool:
        return (
            self.tag in _EXCLUDED_TAGS
            or bool(self.classes() & _EXCLUDED_CLASSES)
            or "hidden" in self.attrs
            or self.attrs.get("aria-hidden", "").casefold() == "true"
            or bool(_HIDDEN_STYLE.search(self.attrs.get("style", "")))
            or (self.tag == "blockquote" and "cite" in self.attrs)
        )

    def media_group(self) -> bool:
        # NASA WordPress commonly puts the figcaption next to the figure in this wrapper.
        classes = self.classes()
        return "hds-media-wrapper" in classes or (
            self.tag == "figure" and "wp-block-table" not in classes
        )


class _Markup(HTMLParser):
    CDATA_CONTENT_ELEMENTS = ("script", "style", "iframe", "noembed", "noframes", "textarea", "xmp")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Element("", {})
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.stack[-1].tag == "p" and tag in _CLOSE_PARAGRAPH:
            # A block start implicitly closes a paragraph in HTML.
            self.handle_endtag("p")
        element = _Element(tag, {key: value or "" for key, value in attrs})
        self.stack[-1].children.append(element)
        if tag not in _VOID:
            if len(self.stack) >= 64:
                raise ValueError("Article markup depth exceeds limit")
            self.stack.append(element)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, 0, -1):
            open_tag = self.stack[index].tag
            if open_tag == tag:
                del self.stack[index:]
                break
            if open_tag in _EXCLUDED_TAGS:
                break

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


def _elements(parent: _Element) -> Iterator[_Element]:
    for child in parent.children:
        if isinstance(child, str) or child.excluded():
            continue
        yield child
        yield from _elements(child)


def _text_parts(node: _Element) -> Iterator[str]:
    for child in node.children:
        if isinstance(child, str):
            yield child
        elif not child.excluded() and not child.media_group() and child.tag != "figcaption":
            separate = child.tag in _TEXT_SEPARATORS
            if separate:
                yield " "
            yield from _text_parts(child)
            if separate:
                yield " "


def _photo(node: _Element) -> tuple[str | None, str | None]:
    elements = list(_elements(node))
    images = [child for child in elements if child.tag == "img"]
    captions = [child for child in elements if child.tag == "figcaption"]
    if len(images) != 1 or len(captions) != 1:
        return None, None
    attrs = images[0].attrs
    url, alt = attrs.get("src", ""), attrs.get("alt", "")
    if not valid_article_image_url(url) or _MARK.search(alt) or _RESTRICTED.search(alt):
        return None, None
    caption = normalize_text("".join(_text_parts(captions[0])))
    if _RESTRICTED.search(caption) or {"data-copyright", "data-rights"} & attrs.keys():
        return None, None
    credit_nodes = [child for child in _elements(captions[0]) if "hds-credits" in child.classes()]
    if len(credit_nodes) > 1:
        return None, None
    credit = normalize_text("".join(_text_parts(credit_nodes[0]))) if credit_nodes else caption
    credit = _CREDIT_LABEL.split(credit, maxsplit=1)[-1].strip()
    if url.partition("?")[0] == _NASA_JOINT_IMAGE:
        return (_JOINT_IMAGE, _JOINT_CREDIT) if credit == _NASA_JOINT_CREDIT else (None, None)
    if url != _JOINT_IMAGE and re.sub(r"\s*/\s*", "/", credit) in _NASA_CREDITS:
        return url, credit
    return None, None


def _article_parts(node: _Element) -> Iterator[_Element]:
    inline_children: list[_Element | str] = []
    for child in node.children:
        if isinstance(child, str):
            inline_children.append(child)
            continue
        if child.excluded() or child.tag == "figcaption":
            continue
        is_block = child.media_group() or child.tag in _PARAGRAPHS or "more-link" in child.classes()
        if not is_block and child.tag not in _CONTAINERS:
            inline_children.append(child)
            continue
        if inline_children:
            yield _Element("p", {}, inline_children)
            inline_children = []
        if is_block:
            yield child
        else:
            yield from _article_parts(child)
    if inline_children:
        yield _Element("p", {}, inline_children)


def _article_teaser(node: _Element, block: str) -> bool:
    if _TEASER.fullmatch(block) or block.endswith("[...]"):
        return True
    for element in (node, *_elements(node)):
        if "more-link" in element.classes():
            return True
        if element.tag == "a" and element.attrs.get("href") and _TEASER_LINK.match(block):
            if block == normalize_text("".join(_text_parts(element))):
                return True
    return False


def extract_nasa_content(html: str) -> tuple[str | None, str | None, str | None]:
    """Return complete editorial paragraphs and, independently, a reusable credited photo."""
    if not html or len(html) > _MAX_HTML:
        return None, None, None
    parser = _Markup()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, AssertionError):
        return None, None, None
    paragraphs = []
    image_url, image_credit = None, None
    footer = False
    complete = True
    for node in _article_parts(parser.root):
        if node.media_group():
            if image_url is None and not footer:
                image_url, image_credit = _photo(node)
            continue
        block = normalize_text("".join(_text_parts(node)))
        footer = footer or bool(_FOOTER.match(block))
        if _RESTRICTED.search(block):
            complete = False
        if footer or not block or _CREDIT_LABEL.match(block):
            continue
        if _article_teaser(node, block):
            complete = False
        paragraphs.append(block)
    text = "\n\n".join(paragraphs)
    if (
        not complete
        or text.endswith("...")
        or len(text) > _MAX_TEXT
        or len(paragraphs) > _MAX_BLOCKS
    ):
        text = ""
    return text or None, image_url, image_credit
