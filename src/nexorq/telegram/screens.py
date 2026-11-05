from dataclasses import dataclass, replace

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    InlineKeyboardMarkup,
    InputRichMessage,
    LinkPreviewOptions,
    Message,
)

from nexorq.telegram.i18n import tr


def unchanged_message(error: TelegramBadRequest) -> bool:
    return "message is not modified" in error.message.lower()


def missing_message(error: TelegramBadRequest) -> bool:
    return any(
        reason in error.message.lower()
        for reason in ("message to edit not found", "message can't be edited")
    )


@dataclass(frozen=True)
class Screen:
    message: Message
    language: str = "ru"
    edit_id: int | None = None

    def t(self, russian: str, **values) -> str:
        return tr(self.language, russian, **values)

    def keyboard(self, markup: InlineKeyboardMarkup) -> InlineKeyboardMarkup:
        rows = []
        for row in markup.inline_keyboard:
            buttons = []
            for button in row:
                label = button.text
                translated = "✓ " + self.t(label[2:]) if label.startswith("✓ ") else self.t(label)
                buttons.append(button.model_copy(update={"text": translated}))
            rows.append(buttons)
        return InlineKeyboardMarkup(inline_keyboard=rows)

    async def show(
        self, content: str | InputRichMessage, markup: InlineKeyboardMarkup | None = None
    ) -> int:
        keyboard = self.keyboard(markup) if markup is not None else None
        if isinstance(content, str):
            text_args = {
                "text": self.t(content),
                "parse_mode": None,
                "link_preview_options": LinkPreviewOptions(is_disabled=True),
            }
        else:
            text_args = {"rich_message": content}

        if self.edit_id is not None:
            try:
                await self.message.bot.edit_message_text(
                    chat_id=self.message.chat.id,
                    message_id=self.edit_id,
                    reply_markup=keyboard,
                    **text_args,
                )
            except TelegramBadRequest as error:
                if unchanged_message(error):
                    return self.edit_id
                if self.edit_id != self.message.message_id and missing_message(error):
                    # Typed input can outlive the prompt if the user deletes it.
                    return await replace(self, edit_id=None).show(content, markup)
                raise
            return self.edit_id
        elif isinstance(content, InputRichMessage):
            sent = await self.message.bot.send_rich_message(
                chat_id=self.message.chat.id, rich_message=content, reply_markup=keyboard
            )
        else:
            sent = await self.message.answer(reply_markup=keyboard, **text_args)
        return sent.message_id
