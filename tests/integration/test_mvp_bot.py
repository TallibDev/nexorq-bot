import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    EditMessageReplyMarkup,
    EditMessageText,
    SendDocument,
    SendMessage,
    SendRichMessage,
)
from aiogram.types import CallbackQuery, Chat, InlineKeyboardMarkup, Message, Update, User

from nexorq.domain.models import Article, Conversation, Source

pytestmark = pytest.mark.integration

USER_ID = 80000001
OTHER_ID = 80000002
ADMIN_ID = 80000003


class OfflineTelegramSession(BaseSession):
    """Replace only Telegram transport; handlers and database stay real."""

    def __init__(self):
        super().__init__()
        self.requests = []
        self.reject_edits = False
        self.reject_remote_photo = False
        self.panels = {}

    async def close(self):
        pass

    async def make_request(self, bot, method, timeout=None):  # noqa: ASYNC109
        self.requests.append(method)
        if isinstance(method, EditMessageReplyMarkup) and self.reject_edits:
            raise TelegramBadRequest(method, "Bad Request: message is not modified")
        if isinstance(method, AnswerCallbackQuery):
            return True
        if isinstance(method, DeleteMessage):
            self.panels.pop((int(method.chat_id), method.message_id), None)
            return True
        rich = getattr(method, "rich_message", None)
        if self.reject_remote_photo and rich and isinstance(rich.blocks[0].photo.media, str):
            raise TelegramBadRequest(method, "Bad Request: Wrong type of the web page content")
        if isinstance(method, SendDocument):
            return Message(
                message_id=len(self.requests) + 100,
                date=datetime.now(UTC),
                chat=Chat(id=int(method.chat_id), type="private"),
            )
        if isinstance(
            method, (SendMessage, SendRichMessage, EditMessageText, EditMessageReplyMarkup)
        ):
            chat_id = int(method.chat_id)
            message_id = getattr(method, "message_id", None) or len(self.requests) + 100
            key = (chat_id, message_id)
            if isinstance(method, EditMessageReplyMarkup):
                panel = self.panels[key]
                panel.reply_markup = method.reply_markup
            else:
                rich = getattr(method, "rich_message", None)
                text = getattr(method, "text", None) or ""
                if rich and rich.blocks:
                    text = "\n".join(
                        block.text
                        for block in rich.blocks
                        if isinstance(getattr(block, "text", None), str)
                    )
                panel = SimpleNamespace(
                    message_id=message_id,
                    chat_id=chat_id,
                    text=text,
                    reply_markup=method.reply_markup,
                    rich_message=rich,
                    parse_mode=getattr(method, "parse_mode", None),
                )
                self.panels[key] = panel
            return Message(
                message_id=message_id,
                date=datetime.now(UTC),
                chat=Chat(id=chat_id, type="private"),
                text=panel.text,
                reply_markup=panel.reply_markup
                if isinstance(panel.reply_markup, InlineKeyboardMarkup)
                else None,
            )
        raise AssertionError(f"Unexpected live API operation: {type(method).__name__}")

    async def stream_content(self, *args, **kwargs):
        raise AssertionError("Tests must not download anything")
        yield b""  # pragma: no cover


class BotHarness:
    def __init__(self, store):
        from nexorq.telegram.handlers import create_mvp_router

        self.store = store
        self.session = OfflineTelegramSession()
        self.bot = Bot("123456789:synthetic-offline-token-abcdef", session=self.session)
        self.dispatcher = Dispatcher()
        self.dispatcher.include_router(create_mvp_router(store, admin_ids=(ADMIN_ID,)))
        self.update_id = 0

    @property
    def messages(self):
        return list(self.session.panels.values())

    async def start_existing(self, user_id=USER_ID):
        await self.store.ensure_user(user_id, user_id)
        await self.store.update_user(user_id, onboarding_complete=True)
        await self.send("/start", user_id=user_id)

    async def send(
        self, text, user_id=USER_ID, chat_id=None, chat_type="private", language_code=None
    ):
        self.update_id += 1
        await self.dispatcher.feed_update(
            self.bot,
            Update(
                update_id=self.update_id,
                message=Message(
                    message_id=self.update_id,
                    date=datetime.now(UTC),
                    chat=Chat(id=chat_id if chat_id is not None else user_id, type=chat_type),
                    from_user=User(
                        id=user_id, is_bot=False, first_name="Fixture", language_code=language_code
                    ),
                    text=text,
                ),
            ),
        )

    async def click(
        self, data, user_id=USER_ID, chat_id=None, chat_type="private", message_id=None
    ):
        self.update_id += 1
        chat_id = user_id if chat_id is None else chat_id
        candidates = [item for item in self.messages if item.chat_id == chat_id]
        panel = next((item for item in reversed(candidates) if item.message_id == message_id), None)
        if panel is None and message_id is None:
            panel = next(
                (
                    item
                    for item in reversed(candidates)
                    if any(
                        button.callback_data == data
                        for row in getattr(item.reply_markup, "inline_keyboard", [])
                        for button in row
                    )
                ),
                candidates[-1] if candidates else None,
            )
        await self.dispatcher.feed_update(
            self.bot,
            Update(
                update_id=self.update_id,
                callback_query=CallbackQuery(
                    id=f"callback-{self.update_id}",
                    chat_instance="offline",
                    from_user=User(id=user_id, is_bot=False, first_name="Fixture"),
                    message=Message(
                        message_id=panel.message_id if panel else self.update_id,
                        date=datetime.now(UTC),
                        chat=Chat(id=chat_id, type=chat_type),
                        text=panel.text if panel else None,
                        reply_markup=panel.reply_markup
                        if panel and isinstance(panel.reply_markup, InlineKeyboardMarkup)
                        else None,
                    ),
                    data=data,
                ),
            ),
        )

    def callback(self, label):
        for message in reversed(self.messages):
            rows = getattr(message.reply_markup, "inline_keyboard", [])
            for row in rows:
                for button in row:
                    if label in button.text and button.callback_data:
                        return button.callback_data
        raise AssertionError(f"No visible button containing {label!r}")


@pytest.fixture
async def ui(mvp_store):
    harness = BotHarness(mvp_store)
    yield harness
    await harness.bot.session.close()


@pytest.fixture
async def articles(mvp_store):
    now = datetime.now(UTC)
    async with mvp_store.sessions.begin() as session:
        session.add(
            Source(
                key="ui-fixture",
                name="Fixture source",
                url="https://example.org/rss",
                category="technology",
            )
        )
        await session.flush()
        result = []
        for number in range(7):
            article = Article(
                source_key="ui-fixture",
                source_name="Fixture source",
                title=f"<b>Robot {number}</b>",
                summary="A short stored source excerpt.",
                full_text="First paragraph of the release.\n\n"
                + "One complete paragraph. " * 65
                + "\n\nFinal paragraph of the release.",
                url=f"https://example.org/news/{number}",
                fingerprint=f"{number:064x}",
                published_at=now - timedelta(minutes=7 - number),
                fetched_at=now,
                category="technology",
            )
            session.add(article)
            result.append(article)
        await session.flush()
        return result


@pytest.mark.parametrize(
    "language,heading,finish",
    [
        ("ru", "Ваши интересы", "Настройка завершена"),
        ("uk", "Ваші інтереси", "Налаштування завершено"),
        ("en", "Your interests", "Setup complete"),
    ],
)
async def test_first_start_guides_country_zone_language_topics_and_notifications(
    ui,
    mvp_store,
    language,
    heading,
    finish,
):
    from nexorq.domain.geography import country_timezones

    await ui.send("/start")
    panel_id = ui.messages[-1].message_id
    user = await mvp_store.get_user(USER_ID)
    assert not user.onboarding_complete and not user.timezone_confirmed
    await ui.click("nq:loc:continent:EU", message_id=panel_id)
    await ui.click("nq:loc:country:JP", message_id=panel_id)
    assert (await mvp_store.get_user(USER_ID)).country_code is None
    await ui.click("nq:loc:country:UA", message_id=panel_id)
    index = country_timezones("UA").index("Europe/Kyiv")
    await ui.click(f"nq:loc:zone:UA:{index}", message_id=panel_id)
    await ui.click(f"nq:lang:{language}", message_id=panel_id)
    assert heading in ui.messages[-1].text
    await ui.click("nq:topic:feed:science", message_id=panel_id)
    await ui.click("nq:setup:notify", message_id=panel_id)
    assert not (await mvp_store.get_user(USER_ID)).morning_enabled
    await ui.click("nq:toggle:evening_enabled", message_id=panel_id)
    await ui.click("nq:setup:done", message_id=panel_id)
    user = await mvp_store.get_user(USER_ID)
    assert user.onboarding_complete and user.timezone_confirmed
    assert (user.continent, user.country_code, user.timezone, user.language) == (
        "EU",
        "UA",
        "Europe/Kyiv",
        language,
    )
    assert user.evening_enabled and "science" not in user.topics
    assert len(ui.messages) == 1 and finish in ui.messages[-1].text
    await ui.send("/start")
    assert (await mvp_store.get_user(USER_ID)).timezone == "Europe/Kyiv"
    assert len(ui.messages[-1].reply_markup.inline_keyboard) >= 3


async def test_settings_validation_and_cancel_keep_existing_preferences(ui, mvp_store):
    await ui.start_existing()
    await ui.send("/settings")
    await ui.click(ui.callback("Часовой пояс"))
    await ui.send("NoSuch/Timezone")
    assert (await mvp_store.get_user(USER_ID)).timezone == "Europe/Kyiv"
    assert await mvp_store.get_state(USER_ID) is not None
    await ui.send("Europe/Warsaw")
    assert (await mvp_store.get_user(USER_ID)).timezone == "Europe/Warsaw"
    await ui.send("Уведомления")
    await ui.click(ui.callback("Время утра"))
    await ui.send("27:63")
    assert (await mvp_store.get_user(USER_ID)).morning_time == "08:00"
    await ui.send("09:15")
    assert (await mvp_store.get_user(USER_ID)).morning_time == "09:15"
    await ui.send("Интересы")
    await ui.click(ui.callback("Ключевые слова"))
    await ui.send(",".join(f"word{number}" for number in range(11)))
    assert (await mvp_store.get_user(USER_ID)).keywords == []
    await ui.send("/cancel")
    assert await mvp_store.get_state(USER_ID) is None
    await ui.start_existing()
    assert (await mvp_store.get_user(USER_ID)).morning_time == "09:15"


@pytest.mark.parametrize(
    "command, heading",
    [
        ("/menu", "Главное меню"),
        ("/start", "Главное меню"),
        ("/favorites", "Избранное"),
        ("/news", "Персональная лента"),
    ],
)
async def test_commands_replace_the_country_picker_during_onboarding(
    ui, mvp_store, command, heading
):
    await ui.send("/start")
    panel_id = ui.messages[-1].message_id
    await ui.click("nq:loc:continent:EU", message_id=panel_id)
    await ui.send(command)
    assert len(ui.messages) == 1 and ui.messages[-1].message_id == panel_id
    assert heading in ui.messages[-1].text
    assert not (await mvp_store.get_user(USER_ID)).onboarding_complete
    await ui.click("nq:loc:country:UA", message_id=panel_id)
    assert (await mvp_store.get_user(USER_ID)).country_code is None
    if command in {"/start", "/menu"}:
        assert ui.callback("Продолжить настройку") == "nq:setup:resume"
        assert ui.callback("Помощь") == "nq:nav:help"


async def test_region_back_returns_to_interests_and_country_label_follows_selection(ui, mvp_store):
    await ui.start_existing()
    await ui.send("Интересы")
    panel_id = ui.messages[-1].message_id
    await ui.click(ui.callback("Регион"), message_id=panel_id)
    await ui.click(ui.callback("Назад"), message_id=panel_id)
    assert "Ваши интересы" in ui.messages[-1].text
    await ui.click(ui.callback("Регион"), message_id=panel_id)
    await ui.click("nq:loc:continent:NA", message_id=panel_id)
    await ui.click("nq:loc:country:CA", message_id=panel_id)
    await ui.click("nq:loc:zone:CA:0", message_id=panel_id)
    assert len(ui.messages) == 2 and ui.messages[-1].message_id == panel_id
    assert (await mvp_store.get_user(USER_ID)).country_code == "CA"
    rows = ui.messages[-1].reply_markup.inline_keyboard
    assert any(button.text == "✓ Канада" for row in rows for button in row)
    for label in ("Ключевые слова", "Регион"):
        assert any(len(row) == 1 and row[0].text == label for row in rows)


async def test_main_navigation_on_another_panel_closes_the_region_picker(ui, mvp_store):
    await ui.start_existing()
    home_id = ui.messages[-1].message_id
    await ui.send("/settings")
    location_id = ui.messages[-1].message_id
    await ui.click(ui.callback("Регион"), message_id=location_id)
    await ui.click("nq:nav:favorites", message_id=home_id)
    assert [panel.message_id for panel in ui.messages] == [home_id]
    assert "Избранное" in ui.messages[-1].text
    assert not (await mvp_store.get_state(USER_ID))[0].startswith("location")


async def test_feed_and_notification_topics_are_independent(ui, mvp_store):
    await ui.start_existing()
    await ui.send("Интересы")
    await ui.click("nq:topic:feed:technology")
    user = await mvp_store.get_user(USER_ID)
    assert "technology" not in user.topics
    assert "technology" in user.notify_topics
    await ui.send("Уведомления")
    await ui.click(ui.callback("Темы уведомлений"))
    await ui.click("nq:topic:notify:science")
    user = await mvp_store.get_user(USER_ID)
    assert "science" in user.topics
    assert "science" not in user.notify_topics


async def test_topic_click_edits_the_existing_panel_without_sending_a_copy(ui):
    await ui.start_existing()
    await ui.send("Интересы")
    before = len(ui.session.requests)
    await ui.click("nq:topic:feed:technology")
    operations = ui.session.requests[before:]
    assert not any(isinstance(operation, SendMessage) for operation in operations)
    (edit,) = [operation for operation in operations if isinstance(operation, EditMessageText)]
    assert "Ваши интересы" in edit.text
    assert any(
        button.text == "Технологии" for row in edit.reply_markup.inline_keyboard for button in row
    )


async def test_feed_paginates_searches_and_saves_only_own_favorite(ui, mvp_store, articles):
    await ui.start_existing()
    before = len(ui.messages)
    await ui.send("/news")
    (card,) = ui.messages[before:]
    assert "Robot 6" in card.text
    assert card.rich_message.blocks[0].type == "photo"
    await ui.click(ui.callback("Далее"))
    assert len(ui.messages) == before + 1
    assert ui.messages[-1].message_id == card.message_id
    assert "Robot 5" in ui.messages[-1].text
    await ui.click(ui.callback("Сохранить"))
    assert await mvp_store.is_favorite(USER_ID, articles[5].id)
    assert not await mvp_store.is_favorite(OTHER_ID, articles[5].id)
    await ui.send("/favorites")
    assert "Robot 5" in ui.messages[-1].text
    await ui.send("/news")
    await ui.click(ui.callback("Поиск"))
    prompt_id = ui.messages[-1].message_id
    before = len(ui.messages)
    await ui.send("Robot 4")
    assert len(ui.messages) == before
    assert ui.messages[-1].message_id == prompt_id
    assert "Robot 4" in ui.messages[-1].text
    assert await mvp_store.get_state(USER_ID) is not None


async def test_an_older_feed_panel_keeps_its_filter_when_another_panel_opens(ui, articles):
    await ui.start_existing()
    await ui.send("/news")
    await ui.click("nq:category:technology")
    panel_id = ui.messages[-1].message_id
    next_page = ui.callback("Далее")
    await ui.send("/favorites")
    await ui.click(next_page, message_id=panel_id)
    original = next(panel for panel in ui.messages if panel.message_id == panel_id)
    assert "Robot 5" in original.text
    assert "Пока пусто" in ui.messages[-1].text


async def test_paging_an_old_feed_does_not_cancel_the_current_search_prompt(
    ui, mvp_store, articles
):
    await ui.start_existing()
    await ui.send("/news")
    feed_id = ui.messages[-1].message_id
    next_page = ui.callback("Далее")
    await ui.send("/news")
    await ui.click(ui.callback("Поиск"))
    prompt_id = ui.messages[-1].message_id
    await ui.click(next_page, message_id=feed_id)
    state = await mvp_store.get_state(USER_ID)
    assert state is not None and state[0] == "input_search"
    await ui.send("Robot 4")
    assert ui.messages[-1].message_id == prompt_id
    assert "Robot 4" in ui.messages[-1].text


async def test_stale_save_leaves_the_current_article_and_keyboard_intact(ui, mvp_store, articles):
    await ui.start_existing()
    await ui.send("/news")
    panel_id = ui.messages[-1].message_id
    old_save = ui.callback("Сохранить")
    await ui.click(ui.callback("Далее"), message_id=panel_id)
    current_save = ui.callback("Сохранить")
    await ui.click(old_save, message_id=panel_id)
    assert ui.callback("Сохранить") == current_save
    assert not await mvp_store.is_favorite(USER_ID, articles[6].id)


async def test_private_ownership_and_invalid_callbacks_never_change_other_user(ui, mvp_store):
    await ui.send("/start", chat_id=OTHER_ID)
    assert await mvp_store.get_user(USER_ID) is None
    await ui.send("/start", chat_id=-80000001, chat_type="group")
    assert await mvp_store.get_user(USER_ID) is None
    await ui.start_existing()
    before = (await mvp_store.get_user(USER_ID)).revision
    for data in ("nq:topic:feed:forged", "nq:favorite:-1", "nq:page:999999999999", "x" * 65):
        await ui.click(data)
    await ui.click("nq:topic:feed:science", chat_id=OTHER_ID)
    after = (await mvp_store.get_user(USER_ID)).revision
    assert before == after
    answers = [item for item in ui.session.requests if isinstance(item, AnswerCallbackQuery)]
    assert len(answers) == 5


async def test_export_and_delete_require_own_explicit_current_confirmation(ui, mvp_store):
    await ui.start_existing()
    await ui.send("/settings")
    await ui.click(ui.callback("Экспорт"))
    files = [item for item in ui.session.requests if isinstance(item, SendDocument)]
    assert len(files) == 1
    assert files[0].chat_id == USER_ID
    exported = json.loads(files[0].document.data)
    assert str(USER_ID) in json.dumps(exported)
    await ui.click("nq:delete:yes:forged")
    assert await mvp_store.get_user(USER_ID) is not None
    await ui.send("/settings")
    await ui.click(ui.callback("Удалить профиль"))
    confirmation = ui.callback("Да, удалить")
    await ui.start_existing(user_id=OTHER_ID)
    await ui.send("/settings", user_id=OTHER_ID)
    await ui.click(ui.callback("Удалить профиль"), user_id=OTHER_ID)
    await ui.click(confirmation, user_id=OTHER_ID)
    assert await mvp_store.get_user(USER_ID) is not None
    assert await mvp_store.get_user(OTHER_ID) is not None
    await ui.click(confirmation)
    assert await mvp_store.get_user(USER_ID) is None
    await ui.click(confirmation)
    assert await mvp_store.get_user(USER_ID) is None


async def test_admin_access_is_checked_again_for_each_callback(ui, mvp_store, articles):
    await ui.start_existing()
    await ui.send("/admin")
    assert not await mvp_store.delivery_paused()
    await ui.click("nq:admin:pause")
    assert not await mvp_store.delivery_paused()
    await ui.start_existing(user_id=ADMIN_ID)
    await ui.send("/admin", user_id=ADMIN_ID)
    await ui.click("nq:admin:pause", user_id=ADMIN_ID)
    assert await mvp_store.delivery_paused()
    await ui.click("nq:admin:resume", user_id=USER_ID)
    assert await mvp_store.delivery_paused()
    await ui.send("/review", user_id=ADMIN_ID)
    await ui.click(f"nq:admin:preview:{articles[0].id}", user_id=ADMIN_ID)
    approval = ui.callback("Подтвердить срочную")
    await ui.click(approval, user_id=USER_ID)
    assert not (await mvp_store.get_article(articles[0].id)).urgent_approved
    await ui.click(approval, user_id=ADMIN_ID)
    assert (await mvp_store.get_article(articles[0].id)).urgent_approved
    assert (await mvp_store.stats())["pending"] == 0


async def test_stale_telegram_markup_does_not_undo_a_saved_article(ui, mvp_store, articles):
    await ui.start_existing()
    await ui.send("/news")
    before = len(ui.messages)
    ui.session.reject_edits = True
    await ui.click(ui.callback("Сохранить"))
    assert await mvp_store.is_favorite(USER_ID, articles[-1].id)
    assert len(ui.messages) == before
    assert isinstance(ui.session.requests[-1], AnswerCallbackQuery)


async def test_non_ascii_confirmation_is_rejected_without_losing_pending_delete(ui, mvp_store):
    await ui.start_existing()
    await ui.send("/settings")
    await ui.click(ui.callback("Удалить профиль"))
    valid_confirmation = ui.callback("Да, удалить")
    await ui.click("nq:delete:yes:подделка")
    assert await mvp_store.get_user(USER_ID) is not None
    await ui.click(valid_confirmation)
    assert await mvp_store.get_user(USER_ID) is None


async def test_delivery_opt_in_requires_timezone_then_all_local_settings_persist(ui, mvp_store):
    await ui.start_existing()
    await ui.click("nq:toggle:morning_enabled")
    assert not (await mvp_store.get_user(USER_ID)).morning_enabled
    await ui.click("nq:input:timezone")
    await ui.send("Europe/Kyiv")
    for field in ("morning_enabled", "evening_enabled", "urgent_enabled", "quiet_enabled"):
        await ui.click(f"nq:toggle:{field}")
    for field, value in (
        ("morning_time", "06:45"),
        ("evening_time", "18:30"),
        ("quiet_start", "22:15"),
        ("quiet_end", "06:30"),
    ):
        await ui.click(f"nq:input:{field}")
        await ui.send(value)
    await ui.click("nq:limit:2")
    await ui.click("nq:input:keywords")
    await ui.send("Robotics, Space Flight")
    user = await mvp_store.get_user(USER_ID)
    assert user.timezone_confirmed
    assert user.morning_enabled and user.evening_enabled and user.urgent_enabled
    assert not user.quiet_enabled
    assert (user.morning_time, user.evening_time, user.quiet_start, user.quiet_end) == (
        "06:45",
        "18:30",
        "22:15",
        "06:30",
    )
    assert user.urgent_limit == 2
    assert user.keywords == ["robotics", "space flight"]
    await ui.click("nq:keywords:clear")
    assert (await mvp_store.get_user(USER_ID)).keywords == []


async def test_input_survives_router_restart_and_expired_delete_is_not_applied(ui, mvp_store):
    from datetime import timedelta

    await ui.start_existing()
    await ui.click("nq:input:timezone")
    restarted = BotHarness(mvp_store)
    try:
        await restarted.send("Europe/London")
        assert (await mvp_store.get_user(USER_ID)).timezone == "Europe/London"
        await restarted.send("/settings")
        await restarted.click(restarted.callback("Удалить профиль"))
        confirmation = restarted.callback("Да, удалить")
        async with mvp_store.sessions.begin() as session:
            state = await session.get(Conversation, USER_ID)
            state.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await restarted.click(confirmation)
        assert await mvp_store.get_user(USER_ID) is not None
    finally:
        await restarted.bot.session.close()


async def test_full_article_and_image_stay_in_the_same_message(ui, mvp_store, articles):
    await ui.start_existing()
    await mvp_store.update_user(USER_ID, topics=[], keywords=[])
    await ui.send("/news")
    panel_id = ui.messages[-1].message_id
    before = len(ui.messages)
    await ui.click("nq:category:technology")
    assert "Fixture source" in ui.messages[-1].text
    assert "Final paragraph" not in ui.messages[-1].text
    await ui.click(ui.callback("Подробнее"))
    article = ui.messages[-1]
    assert article.message_id == panel_id and len(ui.messages) == before
    assert article.rich_message.blocks[0].type == "photo"
    assert "First paragraph of the release." in article.text
    assert "Final paragraph of the release." in article.text
    assert len(article.text) > 1024
    assert any(
        button.url == articles[-1].url
        for row in ui.messages[-1].reply_markup.inline_keyboard
        for button in row
    )
    await ui.click(ui.callback("Кратко"))
    assert "A short stored source excerpt." in ui.messages[-1].text
    assert "Final paragraph" not in ui.messages[-1].text
    assert ui.messages[-1].message_id == panel_id and len(ui.messages) == before
    assert (await mvp_store.get_user(USER_ID)).topics == []


async def test_original_is_linked_when_a_full_body_is_unavailable(ui, mvp_store, articles):
    async with mvp_store.sessions.begin() as session:
        article = await session.get(Article, articles[-1].id)
        article.full_text = None
    await ui.start_existing()
    await ui.send("/news")
    card = ui.messages[-1]
    assert card.rich_message.blocks[0].photo.media.filename.endswith(".jpg")
    assert any(
        button.text == "Подробнее ↗" and button.url == articles[-1].url and not button.callback_data
        for row in card.reply_markup.inline_keyboard
        for button in row
    )


async def test_unavailable_publisher_photo_is_replaced_with_a_cover_in_place(
    ui, mvp_store, articles
):
    image_url = "https://cdn.esahubble.org/archives/images/screen/heic0711a.jpg"
    async with mvp_store.sessions.begin() as session:
        article = await session.get(Article, articles[-1].id)
        article.image_url = image_url
        article.image_credit = "NASA, ESA, and A. Aloisi (STScI/ESA)"
    await ui.start_existing()
    await ui.send("/news")
    card = ui.messages[-1]
    assert card.rich_message.blocks[0].photo.media == image_url
    assert "NASA, ESA" in card.text
    before = len(ui.messages)
    ui.session.reject_remote_photo = True
    await ui.click(ui.callback("Подробнее"))
    updated = ui.messages[-1]
    assert updated.message_id == card.message_id and len(ui.messages) == before
    assert updated.rich_message.blocks[0].photo.media.data.startswith(b"\xff\xd8")
    assert "Final paragraph" in updated.text


async def test_existing_profile_can_pick_country_zone_and_language_without_reset(ui, mvp_store):
    from nexorq.domain.geography import country_timezones

    await ui.start_existing()
    await mvp_store.update_user(USER_ID, topics=["science"], morning_time="06:37")
    await ui.send("/settings")
    panel_id = ui.messages[-1].message_id
    count = len(ui.messages)
    await ui.click("nq:region")
    await ui.click("nq:loc:continent:NA")
    await ui.click("nq:loc:country:US")
    options = country_timezones("US")
    assert len(options) > 1
    await ui.click(f"nq:loc:zone:US:{options.index('America/New_York')}")
    await ui.click("nq:lang:open")
    await ui.click("nq:lang:en")
    user = await mvp_store.get_user(USER_ID)
    assert (user.continent, user.country_code, user.timezone, user.language) == (
        "NA",
        "US",
        "America/New_York",
        "en",
    )
    assert user.topics == ["science"] and user.morning_time == "06:37"
    assert len(ui.messages) == count and ui.messages[-1].message_id == panel_id
    assert "Settings" in ui.messages[-1].text and "United States" in ui.messages[-1].text


async def test_sources_and_admin_confirmation_cannot_be_reused_after_cancel(
    ui, mvp_store, articles
):
    await ui.start_existing(user_id=ADMIN_ID)
    await ui.send("/sources", user_id=ADMIN_ID)
    source_toggle = ui.callback("Выключить источник")
    await ui.click(source_toggle, user_id=USER_ID)
    assert (await mvp_store.list_sources())[0].enabled
    await ui.click(source_toggle, user_id=ADMIN_ID)
    assert not (await mvp_store.list_sources())[0].enabled
    await ui.send("/review", user_id=ADMIN_ID)
    await ui.click(f"nq:admin:preview:{articles[0].id}", user_id=ADMIN_ID)
    confirmation = ui.callback("Подтвердить срочную")
    await ui.click("nq:admin:review", user_id=ADMIN_ID)
    await ui.click(confirmation, user_id=ADMIN_ID)
    assert not (await mvp_store.get_article(articles[0].id)).urgent_approved
    await ui.send("/pause_delivery", user_id=ADMIN_ID)
    assert await mvp_store.delivery_paused()
    await ui.send("/resume_delivery", user_id=ADMIN_ID)
    assert not await mvp_store.delivery_paused()


async def test_myid_is_available_without_creating_a_profile(ui, mvp_store):
    await ui.send("/myid")
    assert str(USER_ID) in ui.messages[-1].text
    assert await mvp_store.get_user(USER_ID) is None
