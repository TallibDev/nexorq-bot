from datetime import UTC, datetime

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import SendMessage
from aiogram.types import Chat, Message, Update, User


class OfflineTelegramSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.messages = []

    async def close(self):
        pass

    async def make_request(self, bot, method, timeout=None):  # noqa: ASYNC109 - aiogram API
        if not isinstance(method, SendMessage):
            raise AssertionError(f"Unexpected Telegram method: {type(method).__name__}")
        self.messages.append(method)
        return Message(
            message_id=2,
            date=datetime.now(UTC),
            chat=Chat(id=int(method.chat_id), type="private"),
            text=method.text,
        )

    async def stream_content(self, *args, **kwargs):
        raise AssertionError("File downloads are not part of the foundation")
        yield b""  # pragma: no cover


@pytest.mark.parametrize("command", ["/start", "/help"])
async def test_service_command_replies_with_working_menu(command, mvp_store):
    from nexorq.bootstrap.bot import create_dispatcher

    session = OfflineTelegramSession()
    bot = Bot("123456789:synthetic-token-for-tests-only-abcde", session=session)
    update = Update(
        update_id=1,
        message=Message(
            message_id=1,
            date=datetime.now(UTC),
            chat=Chat(id=42, type="private"),
            from_user=User(id=42, is_bot=False, first_name="Fixture"),
            text=command,
        ),
    )
    try:
        await create_dispatcher(mvp_store).feed_update(bot, update)
    finally:
        await bot.session.close()
    assert len(session.messages) >= 1
    response = session.messages[0]
    assert response.chat_id == 42
    assert "NEXORQ" in response.text
    assert response.reply_markup is not None


async def test_bot_does_not_handle_commands_in_group_chats(mvp_store):
    from nexorq.bootstrap.bot import create_dispatcher

    session = OfflineTelegramSession()
    bot = Bot("123456789:synthetic-token-for-tests-only-abcde", session=session)
    update = Update(
        update_id=2,
        message=Message(
            message_id=1,
            date=datetime.now(UTC),
            chat=Chat(id=-42, type="group", title="Fixture"),
            from_user=User(id=42, is_bot=False, first_name="Fixture"),
            text="/start",
        ),
    )
    try:
        await create_dispatcher(mvp_store).feed_update(bot, update)
    finally:
        await bot.session.close()
    assert not session.messages
