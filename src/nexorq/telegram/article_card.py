import os
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from aiogram.types import (
    BufferedInputFile,
    InputMediaPhoto,
    InputRichBlockFooter,
    InputRichBlockParagraph,
    InputRichBlockPhoto,
    InputRichBlockSectionHeading,
    InputRichMessage,
    RichTextUrl,
)
from PIL import Image, ImageDraw, ImageFont

from nexorq.domain.models import Article
from nexorq.domain.store import TOPICS
from nexorq.telegram.i18n import tr
from nexorq.telegram.render import article_metadata, short_text


@lru_cache(maxsize=16)
def _font(size: int, *, bold: bool = False):
    windows_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for candidate in (
        windows_fonts / ("segoeuib.ttf" if bold else "segoeui.ttf"),
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
        if bold
        else "/System/Library/Fonts/Supplemental/Arial.ttf",
    ):
        try:
            return ImageFont.truetype(str(candidate), size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _fit(text: str, font, width: int) -> str:
    if font.getlength(text) <= width:
        return text
    while text and font.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


@lru_cache(maxsize=96)
def _cover(title: str, source: str, category: str, label: str) -> bytes:
    image = Image.new("RGB", (960, 540), "#101a26")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 12, 540), fill="#64c4bd")
    draw.text((56, 50), "NEXORQ", font=_font(34, bold=True), fill="#eaf4fa")
    draw.text((904, 55), category, font=_font(28), fill="#8bd7d0", anchor="ra")
    draw.line((56, 116, 904, 116), fill="#395465", width=2)
    font = _font(49, bold=True)
    lines = []
    line = ""
    for word in title.split():
        candidate = f"{line} {word}" if line else word
        if line and font.getlength(candidate) > 848:
            lines.append(_fit(line, font, 848))
            line = word
        else:
            line = candidate
    if line:
        lines.append(_fit(line, font, 848))
    if len(lines) > 4:
        lines = lines[:4]
        lines[-1] = _fit(lines[-1].rstrip("…") + "…", font, 848)
    draw.multiline_text((56, 152), "\n".join(lines), font=font, fill="#f5f8fb", spacing=10)
    draw.line((56, 450, 904, 450), fill="#395465", width=2)
    footer = _font(26)
    draw.text((56, 479), _fit(source, footer, 570), font=footer, fill="#b8c9d4")
    draw.text((904, 479), label, font=footer, fill="#b8c9d4", anchor="ra")
    output = BytesIO()
    image.save(output, "JPEG", quality=88, optimize=True)
    return output.getvalue()


def cover_photo(article: Article, language: str) -> BufferedInputFile:
    category = tr(language, TOPICS.get(article.category, "Новости"))
    return BufferedInputFile(
        _cover(
            short_text(article.title, 300),
            short_text(article.source_name, 150),
            category,
            tr(language, "Обложка NEXORQ"),
        ),
        filename=f"nexorq-{article.id}.jpg",
    )


def article_message(
    article: Article,
    timezone: str,
    language: str,
    photo: str | BufferedInputFile,
    *,
    details: bool = False,
    credit: str | None = None,
    license_url: str | None = None,
    position: str | None = None,
) -> InputRichMessage:
    category = tr(language, TOPICS.get(article.category, "Новости"))
    blocks = [InputRichBlockPhoto(photo=InputMediaPhoto(media=photo))]
    if credit:
        blocks.append(InputRichBlockFooter(text=credit))
        if license_url:
            blocks.append(InputRichBlockFooter(text=RichTextUrl(text="CC BY 4.0", url=license_url)))
    blocks.extend(
        [
            InputRichBlockFooter(text=f"{article_metadata(article, timezone)} · {category}"),
            InputRichBlockSectionHeading(text=short_text(article.title, 300), size=3),
        ]
    )
    if details and article.full_text:
        blocks.extend(
            InputRichBlockParagraph(text=paragraph)
            for paragraph in article.full_text.split("\n\n")
            if paragraph.strip()
        )
    elif article.summary:
        blocks.append(InputRichBlockParagraph(text=short_text(article.summary, 360)))
    if position:
        blocks.append(InputRichBlockFooter(text=position))
    return InputRichMessage(blocks=blocks, skip_entity_detection=True)
