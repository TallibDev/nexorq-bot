from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from nexorq.domain.models import Article
from nexorq.telegram.render import safe_original_url

MENU = (
    (("Новости", "news"), ("Интересы", "interests")),
    (("Уведомления", "notify"), ("Избранное", "favorites")),
    (("Настройки", "settings"), ("Помощь", "help")),
)


def main_menu(*, resume_setup: bool = False) -> InlineKeyboardMarkup:
    rows = [[(label, f"nq:nav:{section}") for label, section in row] for row in MENU]
    if resume_setup:
        rows.append([("Продолжить настройку", "nq:setup:resume")])
    return inline(rows)


def inline(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    buttons = []
    for row in rows:
        items = []
        for label, data in row:
            if not 1 <= len(data.encode("utf-8")) <= 64:
                raise ValueError("Callback exceeds Telegram limits")
            items.append(InlineKeyboardButton(text=label, callback_data=data))
        if items:
            buttons.append(items)
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def article_keyboard(
    article: Article, saved: bool, *, details: bool = False, view_id: str | None = None
) -> InlineKeyboardMarkup:
    item = f"{article.id}:{view_id}" if view_id else str(article.id)
    rows = [[("Убрать из избранного" if saved else "Сохранить", f"nq:favorite:{item}")]]
    if article.full_text:
        rows[0].append(
            ("Кратко", f"nq:brief:{item}") if details else ("Подробнее", f"nq:details:{item}")
        )
    keyboard = inline(rows)
    if url := safe_original_url(article.url):
        label = "Оригинал ↗" if article.full_text else "Подробнее ↗"
        keyboard.inline_keyboard.insert(0, [InlineKeyboardButton(text=label, url=url)])
    return keyboard
