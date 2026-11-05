from dataclasses import replace

from nexorq.domain.geography import (
    CONTINENTS,
    country_continent,
    country_name,
    country_options,
    country_timezones,
    timezone_label,
)
from nexorq.domain.models import User
from nexorq.domain.store import Store
from nexorq.telegram.i18n import LANGUAGES
from nexorq.telegram.keyboards import inline
from nexorq.telegram.screens import Screen

STALE = "Кнопка устарела. Откройте нужный раздел заново."
_MANUAL_PROMPT = "Укажите часовой пояс IANA, например Europe/Kyiv"
_PAGE_SIZE = 8


def _index(value: str) -> int:
    if not 1 <= len(value) <= 3 or not value.isascii() or not value.isdecimal():
        raise ValueError(STALE)
    return int(value)


def _page_rows(
    options: list[tuple[str, str]], page: int, action: str
) -> list[list[tuple[str, str]]]:
    start = page * _PAGE_SIZE
    if page < 0 or (page > 0 and start >= len(options)):
        raise ValueError(STALE)
    stop = start + _PAGE_SIZE
    rows = [[option] for option in options[start:stop]]
    navigation = []
    if page:
        navigation.append(("‹ Назад", f"nq:loc:{action}:{page - 1}"))
    if stop < len(options):
        navigation.append(("Далее ›", f"nq:loc:{action}:{page + 1}"))
    if navigation:
        rows.append(navigation)
    return rows


class ProfileSetup:
    def __init__(self, store: Store):
        self.store = store

    async def start(
        self, screen: Screen, user: User, *, setup: bool, return_to: str = "home"
    ) -> None:
        rows = [
            [(labels.get(screen.language, labels["en"]), f"nq:loc:continent:{code}")]
            for code, labels in CONTINENTS.items()
        ]
        rows.append([("Назад", "nq:loc:back")])
        title = screen.t("Выберите континент")
        if setup:
            title = screen.t("Настройка NEXORQ") + "\n\n" + title
        panel_id = await screen.show(title, inline(rows))
        await self.store.set_state(
            user.telegram_id,
            "location",
            {"setup": setup, "step": "continent", "panel_id": panel_id, "return_to": return_to},
        )

    async def language(self, screen: Screen, user: User, *, setup: bool) -> None:
        rows = [
            [(f"✓ {name}" if code == user.language else name, f"nq:lang:{code}")]
            for code, name in LANGUAGES.items()
        ]
        rows.append([("Назад" if setup else "К настройкам", "nq:lang:back")])
        panel_id = await screen.show("Выберите язык", inline(rows))
        await self.store.set_state(
            user.telegram_id, "language", {"setup": setup, "panel_id": panel_id}
        )

    async def _countries(
        self, screen: Screen, user: User, data: dict, continent: str, page: int = 0
    ) -> None:
        options = country_options(continent, screen.language)
        rows = _page_rows(
            [(name, f"nq:loc:country:{code}") for code, name in options], page, "page"
        )
        rows.append([("Назад", "nq:loc:back")])
        await self.store.set_state(
            user.telegram_id,
            "location",
            {
                **data,
                "step": "country",
                "continent": continent,
                "country_page": page,
                "panel_id": screen.edit_id,
            },
        )
        title = screen.t("Выберите страну")
        await screen.show(title, inline(rows))

    async def _zones(self, screen: Screen, user: User, data: dict, page: int = 0) -> None:
        country = data["country"]
        zones = country_timezones(country)
        options = [
            (timezone_label(zone), f"nq:loc:zone:{country}:{index}")
            for index, zone in enumerate(zones)
        ]
        rows = _page_rows(options, page, "zpage")
        rows.extend([[("Другой часовой пояс", "nq:loc:manual")], [("Назад", "nq:loc:back")]])
        await self.store.set_state(
            user.telegram_id,
            "location",
            {**data, "step": "timezone", "zone_page": page, "panel_id": screen.edit_id},
        )
        title = screen.t("Выберите часовой пояс")
        location = screen.t("Страна: {country}", country=country_name(country, screen.language))
        await screen.show(f"{title}\n\n{location}", inline(rows))

    async def _save_location(
        self, screen: Screen, user: User, data: dict, zone: str
    ) -> tuple[str | None, User]:
        continent, country = data["continent"], data["country"]
        if country_continent(country) != continent:
            raise ValueError(STALE)
        user = await self.store.update_user(
            user.telegram_id,
            continent=continent,
            country_code=country,
            timezone=zone,
            timezone_confirmed=True,
            region="ua" if country == "UA" else "world",
        )
        if data["setup"]:
            await self.language(screen, user, setup=True)
            return None, user
        await self.store.clear_state(user.telegram_id)
        return data.get("return_to", "settings"), user

    async def input_timezone(
        self, screen: Screen, user: User, text: str
    ) -> tuple[str | None, User]:
        state = await self.store.get_state(user.telegram_id)
        if not state or state[0] != "location_manual":
            raise ValueError(STALE)
        data = state[1]
        screen = replace(screen, edit_id=data.get("panel_id"))
        try:
            return await self._save_location(screen, user, data, text.strip())
        except ValueError as error:
            await screen.show(
                screen.t(str(error)),
                inline([[("Назад", "nq:loc:back")]]),
            )
            return None, user

    async def handle(self, screen: Screen, user: User, parts: list[str]) -> tuple[str | None, User]:
        state = await self.store.get_state(user.telegram_id)
        if not state or len(parts) < 3 or parts[0] != "nq":
            raise ValueError(STALE)
        name, data = state
        if not isinstance(data.get("setup"), bool):
            raise ValueError(STALE)
        panel_id = data.get("panel_id")
        if panel_id is not None and panel_id != screen.edit_id:
            raise ValueError(STALE)
        if name == "language" and parts[1] == "lang" and len(parts) == 3:
            return await self._select_language(screen, user, parts[2], setup=data["setup"])
        if name in {"location", "location_manual"} and parts[1] == "loc":
            return await self._select_location(screen, user, name, data, parts[2:])
        raise ValueError(STALE)

    async def _select_language(
        self, screen: Screen, user: User, choice: str, *, setup: bool
    ) -> tuple[str | None, User]:
        if choice == "back":
            if setup:
                await self.start(screen, user, setup=True)
                return None, user
            await self.store.clear_state(user.telegram_id)
            return "settings", user
        if choice not in LANGUAGES:
            raise ValueError(STALE)
        user = await self.store.update_user(user.telegram_id, language=choice)
        await self.store.clear_state(user.telegram_id)
        return ("interests" if setup else "settings"), user

    async def _select_location(
        self, screen: Screen, user: User, name: str, data: dict, action: list[str]
    ) -> tuple[str | None, User]:
        step = "manual" if name == "location_manual" else data.get("step")
        continent = data.get("continent")
        return_to = data.get("return_to", "home" if data["setup"] else "settings")
        match step, action:
            case "continent", ["continent", chosen] if chosen in CONTINENTS:
                await self._countries(screen, user, data, chosen)
            case "continent", ["back"]:
                await self.store.clear_state(user.telegram_id)
                return return_to, user
            case "country", ["back"]:
                await self.start(screen, user, setup=data["setup"], return_to=return_to)
            case "country", ["page", value]:
                await self._countries(screen, user, data, data["continent"], _index(value))
            case "country", ["country", chosen] if (
                continent in CONTINENTS
                and chosen.isupper()
                and country_continent(chosen) == continent
            ):
                await self._zones(screen, user, {**data, "country": chosen})
            case "timezone", ["zpage", value]:
                await self._zones(screen, user, data, _index(value))
            case "timezone", ["zone", chosen, value] if chosen == data.get("country"):
                choices = country_timezones(chosen)
                index = _index(value)
                if index >= len(choices):
                    raise ValueError(STALE)
                return await self._save_location(screen, user, data, choices[index])
            case "timezone", ["back"]:
                await self._countries(screen, user, data, data["continent"], data["country_page"])
            case "timezone", ["manual"]:
                await self.store.set_state(
                    user.telegram_id, "location_manual", {**data, "panel_id": screen.edit_id}
                )
                await screen.show(_MANUAL_PROMPT, inline([[("Назад", "nq:loc:back")]]))
            case "manual", ["back"]:
                await self._zones(screen, user, data, data["zone_page"])
            case _:
                raise ValueError(STALE)
        return None, user
