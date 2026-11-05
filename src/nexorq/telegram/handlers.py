import hashlib
import json
import re
import secrets
from collections import OrderedDict
from dataclasses import replace
from time import monotonic

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from nexorq.domain.models import Article, User
from nexorq.domain.store import TOPICS, Store, canonical_topic, profile_country
from nexorq.news.article_content import article_image_license_url, valid_article_image_url
from nexorq.news.feeds import COUNTRY_BY_SOURCE
from nexorq.telegram.article_card import article_message, cover_photo
from nexorq.telegram.i18n import normalize_language, tr
from nexorq.telegram.keyboards import article_keyboard, inline, main_menu
from nexorq.telegram.onboarding import ProfileSetup
from nexorq.telegram.rate_limit import RateLimitMiddleware
from nexorq.telegram.render import (
    on_off,
    render_article,
    render_preferences,
    safe_original_url,
    selected_topics,
    short_text,
    topic_label,
)
from nexorq.telegram.screens import Screen, missing_message, unchanged_message

HELP_TEXT = (
    "NEXORQ — новости по вашим интересам.\n\n"
    "Новости: персональная лента, категории и поиск по вашей ленте. "
    "Кнопки «Назад» и «Далее» меняют текущую карточку. «Подробнее» раскрывает статью "
    "или открывает оригинал у источника. «Сохранить» добавляет новость в избранное.\n\n"
    "Интересы: темы ленты, регион и до 10 ключевых слов. "
    "Темы уведомлений выбираются отдельно.\n\n"
    "Уведомления: утренняя и вечерняя сводки, срочные после проверки "
    "администратором. По умолчанию рассылки выключены. Время — в вашем "
    "подтверждённом часовом поясе; тихие часы действуют и для срочных.\n\n"
    "Тексты новостей остаются на языке источника. "
    "В некоторых темах новостей пока может не быть.\n\n"
    "/menu — меню · /news — новости · /favorites — избранное\n"
    "/settings — настройки, экспорт и удаление\n"
    "/cancel — отменить ввод · /myid — ваш Telegram ID\n"
    "Незаконченный ввод хранится 30 минут."
)

INPUT_PROMPTS = {
    "timezone": (
        "Отправьте часовой пояс IANA, например Europe/Kyiv, Europe/Warsaw "
        "или UTC. Это подтвердит выбранный пояс."
    ),
    "morning_time": "Во сколько присылать утреннюю сводку? Формат ЧЧ:ММ, например 08:00.",
    "evening_time": "Во сколько присылать вечернюю сводку? Формат ЧЧ:ММ, например 20:00.",
    "quiet_start": "Начало тихих часов: ЧЧ:ММ, например 23:00.",
    "quiet_end": "Конец тихих часов: ЧЧ:ММ, например 07:00.",
    "keywords": (
        "Отправьте до 10 ключевых слов или фраз через запятую. "
        "Каждое — от 2 до 60 символов. Новый список заменит прежний."
    ),
    "search": "Что найти в вашей ленте? Отправьте запрос от 2 до 100 символов.",
}
TOGGLE_FIELDS = {
    "morning_enabled",
    "evening_enabled",
    "urgent_enabled",
    "quiet_enabled",
}
ADMIN_COMMANDS = {"/admin", "/sources", "/review", "/pause_delivery", "/resume_delivery"}
SECTIONS = {
    "Новости": "news",
    "Интересы": "interests",
    "Уведомления": "notify",
    "Избранное": "favorites",
    "Настройки": "settings",
    "Помощь": "help",
    "/menu": "home",
    "/news": "news",
    "/favorites": "favorites",
    "/settings": "settings",
}
STALE = "Кнопка устарела. Откройте нужный раздел заново."


def _owner(message: Message) -> int | None:
    sender = message.from_user
    if (
        sender is None
        or sender.is_bot
        or message.chat.type != "private"
        or message.chat.id != sender.id
        or sender.id <= 0
    ):
        return None
    return sender.id


def _positive_id(value: str) -> int:
    if not re.fullmatch(r"[1-9]\d{0,18}", value) or int(value) > 2**63 - 1:
        raise ValueError(STALE)
    return int(value)


def _source_token(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:12]


class _MvpUI:
    def __init__(self, store: Store, admin_ids: tuple[int, ...]):
        self.store = store
        self.admin_ids = frozenset(admin_ids)
        self.setup = ProfileSetup(store)
        self.feed_views: OrderedDict[tuple[int, str], tuple[float, dict]] = OrderedDict()

    async def message(self, message: Message) -> None:
        user_id = _owner(message)
        if user_id is None:
            return
        user = await self.store.get_user(user_id)
        language = user.language if user else normalize_language(message.from_user.language_code)
        screen = Screen(message, language)
        text = (message.text or "").strip()
        command = text.split(maxsplit=1)[0].split("@", 1)[0].lower() if text else ""
        if command == "/myid":
            await screen.show(screen.t("Ваш Telegram ID: {user_id}", user_id=user_id))
            return
        if command == "/help" or text == "Помощь":
            if user is None:
                await screen.show(HELP_TEXT, main_menu())
            else:
                await self._section(screen, user, "help")
            return
        if command in ADMIN_COMMANDS and user_id not in self.admin_ids:
            await screen.show("Эта команда доступна только администратору.")
            return
        if command == "/start":
            first_start = user is None
            user = await self.store.ensure_user(user_id, user_id, language=language)
            if first_start:
                await self.setup.start(screen, user, setup=True)
            else:
                await self._section(screen, user, "home")
            return
        if user is None:
            await screen.show("Начните с /start, чтобы создать свой профиль.")
            return
        if command == "/cancel":
            await self._section(screen, user, "home")
            return
        if command in ADMIN_COMMANDS:
            screen = await self._leave_panel(screen, user_id)
            if command in ("/pause_delivery", "/resume_delivery"):
                await self.store.set_delivery_paused(command == "/pause_delivery", user_id)
                await self._admin(screen)
            elif command == "/sources":
                await self._sources(screen)
            elif command == "/review":
                await self._review(screen, user)
            else:
                await self._admin(screen)
            return
        section = (
            SECTIONS.get(command)
            if text.startswith("/")
            else next(
                (
                    section
                    for label, section in SECTIONS.items()
                    if text in {label, screen.t(label)}
                ),
                None,
            )
        )
        if section:
            await self._section(screen, user, section)
            return
        state = await self.store.get_state(user_id)
        if state and state[0] == "location_manual":
            route, user = await self.setup.input_timezone(screen, user, text)
            if route:
                await self._section(replace(screen, edit_id=state[1].get("panel_id")), user, route)
            return
        if state and state[0].startswith("input_"):
            await self._accept_input(screen, user, state, text)
            return
        if state and state[0] == "onboarding_timezone":
            await self._timezone_confirmation(screen, user)
            return
        if state and state[0] in {"location", "language"}:
            return
        await screen.show(
            "Выберите раздел в меню. Для поиска откройте «Новости».",
            main_menu(resume_setup=not user.onboarding_complete),
        )

    async def callback(self, callback: CallbackQuery) -> None:
        message = callback.message
        user_id = callback.from_user.id
        language = normalize_language(callback.from_user.language_code)
        if (
            not isinstance(message, Message)
            or message.chat.type != "private"
            or message.chat.id != user_id
            or user_id <= 0
            or callback.from_user.is_bot
        ):
            await callback.answer(tr(language, "Откройте личный чат с ботом."))
            return
        user = await self.store.get_user(user_id)
        if user:
            language = user.language
        screen = Screen(message, language, message.message_id)
        data = callback.data or ""
        if not 1 <= len(data.encode()) <= 64 or not data.isascii() or not data.startswith("nq:"):
            await callback.answer(screen.t(STALE))
            return
        if data.startswith("nq:admin:") and user_id not in self.admin_ids:
            await callback.answer(screen.t("Доступ только для администратора."), show_alert=True)
            return
        answer = None
        try:
            if user is None:
                answer = "Профиля нет. Начните с /start."
            else:
                answer = await self._callback_action(screen, user, data)
        except ValueError as error:
            # Store validation messages are public Russian copy, never SQL or raw update data.
            answer = str(error) if str(error) else STALE
        except TelegramBadRequest as error:
            if missing_message(error):
                answer = STALE
            elif not unchanged_message(error):
                raise
        finally:
            await callback.answer(screen.t(answer) if answer else None)

    async def _leave_panel(self, screen: Screen, user_id: int) -> Screen:
        state = await self.store.get_state(user_id)
        if state is None:
            return screen
        if state[0] in {"location", "location_manual", "language"}:
            panel_id = state[1].get("panel_id")
            if type(panel_id) is int and panel_id > 0:
                if screen.edit_id is None:
                    screen = replace(screen, edit_id=panel_id)
                elif screen.edit_id != panel_id:
                    try:
                        await screen.message.bot.delete_message(screen.message.chat.id, panel_id)
                    except TelegramBadRequest as error:
                        if not any(
                            reason in error.message.lower()
                            for reason in (
                                "message to delete not found",
                                "message can't be deleted",
                            )
                        ):
                            raise
        await self.store.clear_state(user_id)
        return screen

    async def _section(self, screen: Screen, user: User, section: str) -> None:
        if section not in {"home", "news", "favorites", "interests", "notify", "settings", "help"}:
            raise ValueError(STALE)
        screen = await self._leave_panel(screen, user.telegram_id)
        if section == "home":
            await screen.show(
                screen.t("Главное меню")
                + "\n\n"
                + screen.t("NEXORQ — новости по вашим интересам."),
                main_menu(resume_setup=not user.onboarding_complete),
            )
        elif section == "news":
            await self._feed(screen, user, {})
        elif section == "favorites":
            await self._feed(screen, user, {"favorites": True})
        elif section == "interests":
            await self._topics(screen, user)
        elif section == "notify":
            await self._notifications(screen, user)
        elif section == "settings":
            await self._settings(screen, user)
        else:
            await screen.show(HELP_TEXT, main_menu(resume_setup=not user.onboarding_complete))

    async def _timezone_confirmation(self, screen: Screen, user: User) -> None:
        await screen.show(
            screen.t("Часовой пояс: {timezone}", timezone=user.timezone)
            + ".\n"
            + screen.t(
                "Подтвердите его, чтобы время сводок было верным. Затем выберем интересы. "
                "Рассылки можно включить позже."
            ),
            inline(
                [
                    [(screen.t("Подтвердить {timezone}", timezone=user.timezone), "nq:tz:confirm")],
                    [("Другой часовой пояс", "nq:input:timezone")],
                ]
            ),
        )

    async def _topics(self, screen: Screen, user: User, *, notifications: bool = False) -> None:
        selected = user.notify_topics if notifications else user.topics
        active = {canonical_topic(key) for key in selected}
        country = profile_country(user)
        mode = "notify" if notifications else "feed"
        choices = [
            (
                f"{'✓ ' if key in active else ''}{topic_label(key, screen.language, country)}",
                f"nq:topic:{mode}:{key}",
            )
            for key in TOPICS
        ]
        rows = [choices[index : index + 2] for index in range(0, len(choices), 2)]
        if notifications:
            title = "Темы уведомлений"
            description = "Выберите темы сводок и срочных. Темы ручной ленты сохраняются отдельно."
            rows.append([("К уведомлениям", "nq:nav:notify")])
        else:
            title = "Ваши интересы"
            description = (
                "Выберите темы персональной ленты. Ключевые слова добавляют подходящие "
                "публикации из других тем. Отсутствие материалов в теме не создаёт рассылку."
            )
            rows.extend(
                [[("Ключевые слова", "nq:input:keywords")], [("Регион", "nq:region:interests")]]
            )
            if user.onboarding_complete:
                rows.extend(
                    [
                        [("Готово — открыть новости", "nq:nav:news")],
                    ]
                )
            else:
                route = "notify" if user.country_code and user.timezone_confirmed else "resume"
                rows.append([("Продолжить", f"nq:setup:{route}")])
            rows.append([("Главное меню", "nq:nav:home")])
        lines = [
            screen.t(title),
            "",
            screen.t(description),
            "",
            screen.t(
                "Выбрано: {topics}", topics=selected_topics(selected, screen.language, country)
            ),
        ]
        if not notifications:
            lines.extend(
                [
                    "",
                    screen.t(
                        "Регион: {region}",
                        region=topic_label("country", screen.language, country)
                        if country
                        else screen.t("не выбран"),
                    ),
                    screen.t(
                        "Ключевые слова: {keywords}",
                        keywords=", ".join(user.keywords) or screen.t("нет"),
                    ),
                ]
            )
        await screen.show("\n".join(lines), inline(rows))

    async def _settings(self, screen: Screen, user: User) -> None:
        await screen.show(
            screen.t("Настройки") + "\n\n" + render_preferences(user, screen.language),
            inline(
                [
                    [("Регион", "nq:region"), ("Язык", "nq:lang:open")],
                    [("Часовой пояс", "nq:input:timezone")],
                    [("Расписание и уведомления", "nq:nav:notify")],
                    [("Экспорт моих данных JSON", "nq:export")],
                    [("Удалить профиль", "nq:delete:ask")],
                    [("Главное меню", "nq:nav:home")],
                ]
            ),
        )

    async def _notifications(self, screen: Screen, user: User) -> None:
        zone_status = screen.t(
            " · подтверждён" if user.timezone_confirmed else " · нужно подтвердить"
        )
        lines = [
            screen.t("Уведомления"),
            "",
            screen.t("Часовой пояс: {timezone}", timezone=user.timezone) + zone_status,
            screen.t(
                "Утро {time}: {state}",
                time=user.morning_time,
                state=on_off(user.morning_enabled, screen.language),
            ),
            screen.t(
                "Вечер {time}: {state}",
                time=user.evening_time,
                state=on_off(user.evening_enabled, screen.language),
            ),
            screen.t(
                "Срочные: {state}, до {limit} в местные сутки",
                state=on_off(user.urgent_enabled, screen.language),
                limit=user.urgent_limit,
            ),
            screen.t(
                "Тихие часы: {state}, {start}–{end}",
                state=on_off(user.quiet_enabled, screen.language),
                start=user.quiet_start,
                end=user.quiet_end,
            ),
            screen.t(
                "Темы: {topics}",
                topics=selected_topics(user.notify_topics, screen.language, profile_country(user)),
            ),
            "",
            screen.t(
                "Срочные проверяет администратор. Тихие часы действуют для всех рассылок. "
                "Изменение времени само по себе не включает рассылку."
            ),
        ]
        rows = [
            [
                (
                    "Выключить утро" if user.morning_enabled else "Включить утро",
                    "nq:toggle:morning_enabled",
                ),
                ("Время утра", "nq:input:morning_time"),
            ],
            [
                (
                    "Выключить вечер" if user.evening_enabled else "Включить вечер",
                    "nq:toggle:evening_enabled",
                ),
                ("Время вечера", "nq:input:evening_time"),
            ],
            [
                (
                    "Выключить срочные" if user.urgent_enabled else "Включить срочные",
                    "nq:toggle:urgent_enabled",
                ),
                ("Лимит срочных", "nq:limits"),
            ],
            [("Тихие часы", "nq:quiet"), ("Темы уведомлений", "nq:topics:notify")],
            [("Часовой пояс", "nq:input:timezone")],
        ]
        if not user.onboarding_complete and user.country_code and user.timezone_confirmed:
            rows.append([("Завершить настройку", "nq:setup:done")])
        elif not user.onboarding_complete:
            rows.append([("Продолжить настройку", "nq:setup:resume")])
        rows.append([("Главное меню", "nq:nav:home")])
        await screen.show("\n".join(lines), inline(rows))

    def _feed_navigation(
        self, view_id: str, offset: int, has_next: bool, *, select_country: bool = False
    ) -> InlineKeyboardMarkup:
        navigation = []
        if offset:
            navigation.append(("‹ Назад", f"nq:page:{view_id}:{offset - 1}"))
        if has_next and offset < 10000:
            navigation.append(("Далее ›", f"nq:page:{view_id}:{offset + 1}"))
        rows = [navigation] if navigation else []
        if select_country:
            rows.append([("Выбрать страну", "nq:region:news")])
        rows.extend(
            [
                [("Моя лента", "nq:nav:news"), ("Категории", "nq:categories")],
                [("Поиск", "nq:input:search"), ("Главное меню", "nq:nav:home")],
            ]
        )
        return inline(rows)

    async def _get_feed(self, user_id: int, view_id: str) -> dict | None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{8}", view_id):
            return None
        key = (user_id, view_id)
        cached = self.feed_views.get(key)
        if cached is not None and cached[0] > monotonic():
            return cached[1]
        self.feed_views.pop(key, None)
        state = await self.store.get_state(user_id)
        if state and state[0] == "feed" and state[1].get("view_id") == view_id:
            return state[1]
        return None

    async def _feed(
        self,
        screen: Screen,
        user: User,
        filters: dict,
        *,
        offset: int = 0,
        view_id: str | None = None,
    ) -> None:
        raw_category = filters.get("category")
        category = canonical_topic(raw_category) if raw_category else None
        country = profile_country(user)
        query = filters.get("query")
        favorites = bool(filters.get("favorites"))
        articles = await self.store.list_articles(
            user.telegram_id,
            category=category,
            query=query,
            favorites=favorites,
            offset=offset,
            limit=2,
        )
        if favorites:
            heading = screen.t("Избранное")
        elif query:
            heading = screen.t("Поиск в вашей ленте: {query}", query=short_text(query, 100))
        elif category:
            heading = screen.t(
                "Новости · {category}", category=topic_label(category, screen.language, country)
            )
        else:
            heading = screen.t("Персональная лента")
        new_view = view_id is None
        view_id = view_id or secrets.token_urlsafe(6)
        feed = {
            "view_id": view_id,
            "category": category,
            "query": query,
            "favorites": favorites,
            "offset": offset,
            "has_next": len(articles) > 1,
            "article_id": articles[0].id if articles else None,
        }
        if articles:
            await self._card(screen, user, articles[0], feed=feed)
        else:
            if favorites:
                explanation = "Пока пусто. Откройте новости и нажмите «Сохранить» под материалом."
            elif query:
                explanation = "Совпадений нет. Попробуйте другой запрос или измените интересы."
            elif offset:
                explanation = "На этой странице материалов больше нет. Вернитесь на предыдущую."
            elif category == "country" and not country:
                explanation = "Выберите страну, чтобы открыть её новости."
            elif category == "country" and country not in COUNTRY_BY_SOURCE.values():
                explanation = "Для этой страны пока нет подключённых источников."
            else:
                explanation = (
                    "Подходящих новостей пока нет. Попробуйте другую категорию или измените "
                    "интересы. Лента появится после получения материалов из источников."
                )
            await screen.show(
                f"{heading}\n\n{screen.t(explanation)}",
                self._feed_navigation(view_id, offset, False, select_country=category == "country"),
            )
        now = monotonic()
        key = (user.telegram_id, view_id)
        self.feed_views.pop(key, None)
        while self.feed_views and (
            len(self.feed_views) >= 4096 or next(iter(self.feed_views.values()))[0] <= now
        ):
            self.feed_views.popitem(last=False)
        self.feed_views[key] = (now + 30 * 60, feed)
        state = None if new_view else await self.store.get_state(user.telegram_id)
        if state is None or state[0] == "feed":
            await self.store.set_state(user.telegram_id, "feed", feed)

    def _card_keyboard(self, article: Article, saved: bool, details: bool, feed: dict | None):
        keyboard = article_keyboard(
            article, saved, details=details, view_id=feed["view_id"] if feed else None
        )
        if feed:
            navigation = self._feed_navigation(feed["view_id"], feed["offset"], feed["has_next"])
            keyboard.inline_keyboard.extend(navigation.inline_keyboard)
        else:
            keyboard.inline_keyboard.extend(
                inline([[("Главное меню", "nq:nav:home")]]).inline_keyboard
            )
        return keyboard

    async def _card(
        self,
        screen: Screen,
        user: User,
        article: Article,
        *,
        details: bool = False,
        feed: dict | None = None,
    ) -> None:
        saved = await self.store.is_favorite(user.telegram_id, article.id)
        keyboard = self._card_keyboard(article, saved, details, feed)
        position = screen.t("Новость {number}", number=feed["offset"] + 1) if feed else None
        image_url = article.image_url
        if image_url and article.image_credit and valid_article_image_url(image_url):
            try:
                await screen.show(
                    article_message(
                        article,
                        user.timezone,
                        screen.language,
                        image_url,
                        details=details,
                        credit=article.image_credit,
                        license_url=article_image_license_url(image_url),
                        position=position,
                    ),
                    keyboard,
                )
                return
            except TelegramBadRequest as error:
                if not any(
                    word in error.message.lower()
                    for word in (
                        "http url",
                        "webpage",
                        "web page content",
                        "upload file by url",
                        "file is too big",
                        "image_process_failed",
                        "photo_invalid",
                        "file identifier",
                    )
                ):
                    raise
        await screen.show(
            article_message(
                article,
                user.timezone,
                screen.language,
                cover_photo(article, screen.language),
                details=details,
                position=position,
            ),
            keyboard,
        )

    async def _begin_input(self, screen: Screen, user: User, field: str) -> None:
        if field not in INPUT_PROMPTS:
            raise ValueError(STALE)
        previous = await self.store.get_state(user.telegram_id)
        onboarding = bool(previous and previous[0] == "onboarding_timezone")
        screen = await self._leave_panel(screen, user.telegram_id)
        await self.store.set_state(
            user.telegram_id,
            "input_" + field,
            {"onboarding": onboarding, "panel_id": screen.edit_id},
        )
        rows = [[("Отмена", "nq:cancel")]]
        if field == "keywords":
            rows.insert(0, [("Очистить ключевые слова", "nq:keywords:clear")])
        await screen.show(
            screen.t(INPUT_PROMPTS[field]) + "\n\n" + screen.t("Отменить: /cancel."), inline(rows)
        )

    async def _accept_input(
        self, screen: Screen, user: User, state: tuple[str, dict], text: str
    ) -> None:
        panel_id = state[1].get("panel_id")
        if type(panel_id) is int and panel_id > 0:
            screen = replace(screen, edit_id=panel_id)
        field = state[0].removeprefix("input_")
        if field not in INPUT_PROMPTS:
            await self.store.clear_state(user.telegram_id)
            await screen.show("Ввод устарел. Выберите действие заново.", main_menu())
            return
        try:
            if field == "search":
                if not 2 <= len(text) <= 100:
                    raise ValueError("Поисковый запрос: от 2 до 100 символов.")
                await self._feed(screen, user, {"query": text})
                return
            if field == "keywords":
                if not text:
                    raise ValueError("Отправьте слова через запятую или нажмите «Очистить».")
                values = [value.strip() for value in re.split(r"[,\n]", text)]
                user = await self.store.update_user(user.telegram_id, keywords=values)
            elif field == "timezone":
                user = await self.store.update_user(
                    user.telegram_id, timezone=text, timezone_confirmed=True
                )
            else:
                user = await self.store.update_user(user.telegram_id, **{field: text})
        except ValueError as error:
            await screen.show(
                screen.t(str(error)) + "\n\n" + screen.t("Попробуйте ещё раз или /cancel."),
                inline([[("Отмена", "nq:cancel")]]),
            )
            return
        await self.store.clear_state(user.telegram_id)
        if field == "keywords" or (field == "timezone" and state[1].get("onboarding")):
            await self._topics(screen, user)
        elif field == "timezone" and user.onboarding_complete:
            await self._settings(screen, user)
        else:
            await self._notifications(screen, user)

    async def _callback_action(self, screen: Screen, user: User, data: str) -> str | None:
        parts = data.split(":")
        user_id = user.telegram_id
        if len(parts) == 3 and parts[1] == "nav":
            await self._section(screen, user, parts[2])
        elif data == "nq:lang:open":
            await self.setup.language(await self._leave_panel(screen, user_id), user, setup=False)
        elif len(parts) >= 3 and parts[1] in ("loc", "lang"):
            route, user = await self.setup.handle(screen, user, parts)
            if route:
                await self._section(replace(screen, language=user.language), user, route)
        elif data == "nq:setup:resume":
            if user.onboarding_complete:
                return STALE
            screen = await self._leave_panel(screen, user_id)
            if user.country_code and user.timezone_confirmed:
                await self.setup.language(screen, user, setup=True)
            else:
                await self.setup.start(screen, user, setup=True)
        elif data == "nq:setup:notify":
            if user.onboarding_complete or not user.country_code or not user.timezone_confirmed:
                return STALE
            await self._notifications(screen, user)
        elif data == "nq:setup:done":
            if user.onboarding_complete or not user.country_code or not user.timezone_confirmed:
                return STALE
            user = await self.store.update_user(user_id, onboarding_complete=True)
            await self.store.clear_state(user_id)
            await screen.show(
                screen.t("Настройка завершена")
                + "\n\n"
                + render_preferences(user, screen.language),
                main_menu(),
            )
        elif data == "nq:cancel":
            await self._section(screen, user, "home")
        elif data == "nq:tz:confirm":
            state = await self.store.get_state(user_id)
            if not state or state[0] != "onboarding_timezone":
                return STALE
            user = await self.store.update_user(user_id, timezone_confirmed=True)
            await self.store.clear_state(user_id)
            await self._topics(screen, user)
        elif len(parts) == 3 and parts[1] == "input":
            await self._begin_input(screen, user, parts[2])
        elif len(parts) == 4 and parts[1] == "topic":
            if parts[2] not in ("feed", "notify") or canonical_topic(parts[3]) not in TOPICS:
                return STALE
            notifications = parts[2] == "notify"
            user = await self.store.toggle_topic(user_id, parts[3], notifications=notifications)
            await self._topics(screen, user, notifications=notifications)
        elif data == "nq:topics:notify":
            await self.store.clear_state(user_id)
            await self._topics(screen, user, notifications=True)
        elif data == "nq:keywords:clear":
            user = await self.store.update_user(user_id, keywords=[])
            await self.store.clear_state(user_id)
            await self._topics(screen, user)
        elif parts[1] == "region" and parts[2:] in ([], ["world"], ["ua"], ["interests"], ["news"]):
            return_to = (
                parts[2] if len(parts) == 3 and parts[2] in {"interests", "news"} else "settings"
            )
            await self.setup.start(
                await self._leave_panel(screen, user_id), user, setup=False, return_to=return_to
            )
        elif len(parts) == 3 and parts[1] == "toggle" and parts[2] in TOGGLE_FIELDS:
            field = parts[2]
            user = await self.store.update_user(user_id, **{field: not getattr(user, field)})
            await self.store.clear_state(user_id)
            await self._notifications(screen, user)
        elif data == "nq:quiet":
            await self.store.clear_state(user_id)
            await screen.show(
                screen.t("Тихие часы: {state}", state=on_off(user.quiet_enabled, screen.language))
                + f"\n{user.quiet_start}–{user.quiet_end} · {user.timezone}\n\n"
                + screen.t(
                    "В это время сводки и срочные не отправляются. Одинаковое начало и конец "
                    "означают тишину на все сутки."
                ),
                inline(
                    [
                        [
                            ("Начало", "nq:input:quiet_start"),
                            ("Конец", "nq:input:quiet_end"),
                        ],
                        [
                            (
                                f"{'Выключить' if user.quiet_enabled else 'Включить'} тихие часы",
                                "nq:toggle:quiet_enabled",
                            )
                        ],
                        [
                            (
                                "К уведомлениям",
                                "nq:nav:notify" if user.onboarding_complete else "nq:setup:notify",
                            )
                        ],
                    ]
                ),
            )
        elif data == "nq:limits":
            await self.store.clear_state(user_id)
            await screen.show(
                screen.t(
                    "Срочных в местные сутки: до {limit}. Выберите новый лимит.",
                    limit=user.urgent_limit,
                ),
                inline(
                    [
                        [(str(limit), f"nq:limit:{limit}") for limit in range(1, 6)],
                        [
                            (
                                "К уведомлениям",
                                "nq:nav:notify" if user.onboarding_complete else "nq:setup:notify",
                            )
                        ],
                    ]
                ),
            )
        elif len(parts) == 3 and parts[1] == "limit" and parts[2] in {"1", "2", "3", "4", "5"}:
            user = await self.store.update_user(user_id, urgent_limit=int(parts[2]))
            await self._notifications(screen, user)
        elif data == "nq:categories":
            screen = await self._leave_panel(screen, user_id)
            country = profile_country(user)
            choices = [
                (topic_label(key, screen.language, country), f"nq:category:{key}") for key in TOPICS
            ]
            await screen.show(
                "Выберите категорию. Здесь можно смотреть темы вне вашей персональной ленты.",
                inline(
                    [choices[index : index + 2] for index in range(0, len(choices), 2)]
                    + [[("Моя лента", "nq:nav:news"), ("Главное меню", "nq:nav:home")]]
                ),
            )
        elif len(parts) == 3 and parts[1] == "category" and canonical_topic(parts[2]) in TOPICS:
            await self._feed(await self._leave_panel(screen, user_id), user, {"category": parts[2]})
        elif len(parts) == 4 and parts[1] == "page":
            if not re.fullmatch(r"\d{1,5}", parts[3]):
                return STALE
            offset = int(parts[3])
            feed = await self._get_feed(user_id, parts[2])
            if offset > 10000 or not feed:
                return STALE
            await self._feed(screen, user, feed, offset=offset, view_id=parts[2])
        elif len(parts) in (3, 4) and parts[1] in ("favorite", "details", "brief"):
            article_id = _positive_id(parts[2])
            article = await self.store.get_article(article_id)
            if article is None:
                return "Материал больше недоступен. Откройте свежую ленту."
            feed = await self._get_feed(user_id, parts[3]) if len(parts) == 4 else None
            if feed and feed["article_id"] != article_id:
                return STALE
            if parts[1] in ("details", "brief"):
                if parts[1] == "details" and not article.full_text:
                    await self._card(screen, user, article, feed=feed)
                    return "Полный текст доступен по кнопке «Подробнее ↗»."
                await self._card(screen, user, article, details=parts[1] == "details", feed=feed)
            else:
                saved = await self.store.toggle_favorite(user_id, article_id)
                markup = screen.message.reply_markup
                brief_action = ":".join(["nq", "brief", *parts[2:]])
                details = bool(
                    markup
                    and any(
                        button.callback_data == brief_action
                        for row in markup.inline_keyboard
                        for button in row
                    )
                )
                keyboard = self._card_keyboard(article, saved, details, feed)
                try:
                    await screen.message.edit_reply_markup(reply_markup=screen.keyboard(keyboard))
                except TelegramBadRequest as error:
                    if not unchanged_message(error) and not missing_message(error):
                        raise
                return "Сохранено в избранном" if saved else "Убрано из избранного"
        elif data == "nq:export":
            exported = await self.store.export_user(user_id)
            document = BufferedInputFile(
                json.dumps(exported, ensure_ascii=False, indent=2).encode("utf-8"),
                filename=f"nexorq-{user_id}.json",
            )
            await screen.message.answer_document(
                document,
                caption=screen.t("Ваш профиль, настройки, избранное и история доставки."),
                parse_mode=None,
            )
        elif data == "nq:delete:ask":
            token = secrets.token_urlsafe(8)
            await self.store.set_state(user_id, "confirm_delete", {"token": token})
            await screen.show(
                "Удалить профиль?\n\n"
                "Настройки, избранное и незаконченный ввод будут удалены; рассылки прекратятся. "
                "Это действие нельзя отменить. Для нового профиля понадобится /start.\n\n"
                "Хеш ID и дата удаления сохраняются отдельно, чтобы профиль не вернулся "
                "в рассылку при восстановлении резервной копии.",
                inline(
                    [
                        [("Отмена", "nq:nav:settings")],
                        [("Да, удалить мой профиль", f"nq:delete:yes:{token}")],
                    ]
                ),
            )
        elif len(parts) == 4 and parts[1:3] == ["delete", "yes"]:
            state = await self.store.get_state(user_id)
            if (
                not state
                or state[0] != "confirm_delete"
                or not secrets.compare_digest(str(state[1].get("token", "")), parts[3])
            ):
                return STALE
            await self.store.delete_user(user_id)
            for key in tuple(self.feed_views):
                if key[0] == user_id:
                    self.feed_views.pop(key)
            await screen.show("Профиль удалён. Рассылки остановлены. Создать новый: /start.")
        elif len(parts) >= 3 and parts[1] == "admin":
            # Keep authorization next to mutations as well as at the callback boundary.
            if user_id not in self.admin_ids:
                return "Доступ только для администратора."
            return await self._admin_callback(screen, user, parts)
        else:
            return STALE
        return None

    async def _admin(self, screen: Screen) -> None:
        stats = await self.store.stats()
        paused = stats["paused"]
        lines = [
            screen.t("Администрирование"),
            "",
            screen.t("Пользователей: {count}", count=stats["users"]),
            screen.t("Материалов: {count}", count=stats["articles"]),
            screen.t("Ожидают доставки: {count}", count=stats["pending"]),
            screen.t("Отправлено: {count}", count=stats["sent"]),
            screen.t("Неопределённый результат: {count}", count=stats["unknown"]),
            screen.t("Доставка: {state}", state=screen.t("на паузе" if paused else "работает")),
        ]
        await screen.show(
            "\n".join(lines),
            inline(
                [
                    [("Источники", "nq:admin:sources"), ("Проверить срочные", "nq:admin:review")],
                    [
                        (
                            "Возобновить доставку" if paused else "Поставить доставку на паузу",
                            "nq:admin:resume" if paused else "nq:admin:pause",
                        )
                    ],
                    [("Главное меню", "nq:nav:home")],
                ]
            ),
        )

    async def _sources(self, screen: Screen) -> None:
        sources = await self.store.list_sources()
        if not sources:
            await screen.show("Источники ещё не настроены. После сбора они появятся здесь.")
            return
        sections = [
            screen.t("Источники\n\nКнопка включает или выключает сбор выбранного источника.")
        ]
        rows = []
        for source in sources:
            success = (
                source.last_success.isoformat(timespec="minutes")
                if source.last_success
                else screen.t("ещё не было")
            )
            name = short_text(source.name, 100)
            sections.append(
                "\n".join(
                    [
                        f"{name} · {on_off(source.enabled, screen.language)}",
                        screen.t(
                            "Тема: {topic}",
                            topic=topic_label(
                                source.category, screen.language, COUNTRY_BY_SOURCE.get(source.key)
                            ),
                        ),
                        screen.t("Последний успешный сбор: {success}", success=success),
                        screen.t(
                            "Последняя ошибка: {error}",
                            error=short_text(source.last_error or screen.t("нет"), 100),
                        ),
                    ]
                )
            )
            toggle = screen.t("Выключить источник" if source.enabled else "Включить источник")
            rows.append(
                [
                    (
                        f"{toggle} · {short_text(name, 34)}",
                        f"nq:admin:source:{_source_token(source.key)}",
                    )
                ]
            )
        rows.append([("Администрирование", "nq:admin:home")])
        await screen.show("\n\n".join(sections), inline(rows))

    async def _review(self, screen: Screen, user: User) -> None:
        candidates = await self.store.review_candidates(limit=5)
        back = [("Администрирование", "nq:admin:home")]
        if not candidates:
            await screen.show(
                "За последние сутки нет материалов для проверки срочной рассылки.", inline([back])
            )
            return
        text = screen.t(
            "Проверка срочных\n\nМатериалы за последние сутки. Откройте предпросмотр и "
            "подтвердите важность. Пользователи получат материал только по своим настройкам."
        )
        titles = [
            f"{index}. {short_text(article.title, 160)}"
            for index, article in enumerate(candidates, 1)
        ]
        preview = screen.t("Предпросмотр срочной")
        rows = [
            [(f"{preview} {index}", f"nq:admin:preview:{article.id}")]
            for index, article in enumerate(candidates, 1)
        ]
        await screen.show(text + "\n\n" + "\n".join(titles), inline([*rows, back]))

    async def _admin_callback(self, screen: Screen, user: User, parts: list[str]) -> str | None:
        user_id = user.telegram_id
        if len(parts) == 3 and parts[2] in ("pause", "resume"):
            await self.store.set_delivery_paused(parts[2] == "pause", user_id)
            await self._admin(screen)
        elif parts == ["nq", "admin", "home"]:
            await self._admin(screen)
        elif parts == ["nq", "admin", "sources"]:
            await self._sources(screen)
        elif parts == ["nq", "admin", "review"]:
            await self.store.clear_state(user_id)
            await self._review(screen, user)
        elif len(parts) == 4 and parts[2] == "source":
            sources = await self.store.list_sources()
            source = next((item for item in sources if _source_token(item.key) == parts[3]), None)
            if source is None:
                return STALE
            enabled = await self.store.toggle_source(source.key, user_id)
            await self._sources(screen)
            return "Источник включён" if enabled else "Источник выключен"
        elif len(parts) == 4 and parts[2] == "preview":
            article_id = _positive_id(parts[3])
            article = await self.store.get_article(article_id)
            candidates = await self.store.review_candidates(limit=20)
            if article is None or article_id not in {item.id for item in candidates}:
                return "Материал уже проверен или устарел. Откройте /review."
            token = secrets.token_urlsafe(8)
            await self.store.set_state(
                user_id, "confirm_urgent", {"article_id": article_id, "token": token}
            )
            keyboard = inline(
                [
                    [("Отмена", "nq:admin:review")],
                    [("Подтвердить срочную", f"nq:admin:approve:{article_id}:{token}")],
                ]
            )
            if url := safe_original_url(article.url):
                keyboard.inline_keyboard.insert(
                    0, [InlineKeyboardButton(text="Оригинал ↗", url=url)]
                )
            await screen.show(
                screen.t("Подтверждение срочной")
                + "\n\n"
                + render_article(article, user.timezone, details=True, language=screen.language)
                + "\n\n"
                + screen.t(
                    "Подтвердите, что материал заслуживает срочной доставки. "
                    "Планирование выполнит служба доставки с учётом интересов, тишины и лимитов."
                ),
                keyboard,
            )
        elif len(parts) == 5 and parts[2] == "approve":
            article_id = _positive_id(parts[3])
            state = await self.store.get_state(user_id)
            if (
                not state
                or state[0] != "confirm_urgent"
                or state[1].get("article_id") != article_id
                or not secrets.compare_digest(str(state[1].get("token", "")), parts[4])
            ):
                return STALE
            approved = await self.store.approve_urgent(article_id, user_id)
            await self.store.clear_state(user_id)
            await screen.show(
                "Материал отмечен как срочный. Служба доставки учтёт настройки пользователей."
                if approved
                else "Материал уже проверен или устарел. Откройте /review.",
            )
        else:
            return STALE
        return None


def create_mvp_router(store: Store, admin_ids: tuple[int, ...] = ()) -> Router:
    router = Router(name="nexorq_mvp")
    throttle = RateLimitMiddleware()
    router.message.middleware(throttle)
    router.callback_query.middleware(throttle)
    ui = _MvpUI(store, admin_ids)
    router.message.register(ui.message, F.chat.type == "private")
    router.callback_query.register(ui.callback)
    return router
