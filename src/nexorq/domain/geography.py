"""Localized country and territory names, geographic groups, and IANA time zones."""

import json
from collections import defaultdict
from importlib.resources import files
from typing import TypedDict

CONTINENTS: dict[str, dict[str, str]] = {
    "AF": {"en": "Africa", "ru": "Африка", "uk": "Африка"},
    "AN": {"en": "Antarctica", "ru": "Антарктида", "uk": "Антарктида"},
    "AS": {"en": "Asia", "ru": "Азия", "uk": "Азія"},
    "EU": {"en": "Europe", "ru": "Европа", "uk": "Європа"},
    "NA": {"en": "North America", "ru": "Северная Америка", "uk": "Північна Америка"},
    "OC": {"en": "Oceania", "ru": "Океания", "uk": "Океанія"},
    "SA": {"en": "South America", "ru": "Южная Америка", "uk": "Південна Америка"},
}


class _Country(TypedDict):
    continent: str
    names: dict[str, str]


_COUNTRIES: dict[str, _Country] = json.loads(
    files("nexorq.domain").joinpath("country_catalog.json").read_text(encoding="utf-8")
)["countries"]


def _load_timezones() -> dict[str, tuple[str, ...]]:
    # zone.tab provides country-specific IANA names, including links for shared time zones.
    table = files("tzdata.zoneinfo").joinpath("zone.tab").read_text(encoding="utf-8")
    zones: dict[str, list[str]] = defaultdict(list)
    for line in table.splitlines():
        if line and not line.startswith("#"):
            country, _, timezone, *_ = line.split("\t")
            zones[country].append(timezone)
    return {country: tuple(choices) for country, choices in zones.items()}


_TIMEZONES = _load_timezones()


def _country(code: str) -> _Country | None:
    return _COUNTRIES.get(code.upper()) if code.isascii() else None


def country_options(continent: str, language: str) -> list[tuple[str, str]]:
    options = [
        (code, country["names"].get(language, country["names"]["en"]))
        for code, country in _COUNTRIES.items()
        if country["continent"] == continent
    ]
    return sorted(options, key=lambda option: option[1].casefold())


def country_name(code: str, language: str) -> str:
    country = _country(code)
    if country is None:
        return code
    return country["names"].get(language, country["names"]["en"])


def country_continent(code: str) -> str | None:
    country = _country(code)
    return country["continent"] if country is not None else None


def country_timezones(code: str) -> tuple[str, ...]:
    return _TIMEZONES.get(code.upper(), ()) if code.isascii() else ()


def timezone_label(zone: str) -> str:
    if "/" not in zone or zone.startswith("Etc/"):
        return zone
    city = zone.rsplit("/", 1)[-1].replace("_", " ")
    return f"{city} · {zone}"
