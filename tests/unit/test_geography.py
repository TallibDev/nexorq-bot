from zoneinfo import ZoneInfo

import pytest

from nexorq.domain.geography import (
    CONTINENTS,
    country_continent,
    country_name,
    country_options,
    country_timezones,
)


@pytest.mark.parametrize(
    ("code", "continent", "language", "name"),
    [
        ("UA", "EU", "uk", "Україна"),
        ("US", "NA", "ru", "Соединенные Штаты"),
        ("JP", "AS", "en", "Japan"),
        ("CL", "SA", "ru", "Чили"),
        ("AU", "OC", "uk", "Австралія"),
        ("KE", "AF", "ru", "Кения"),
        ("AQ", "AN", "en", "Antarctica"),
        ("PR", "NA", "en", "Puerto Rico"),
        ("TW", "AS", "en", "Taiwan"),
    ],
)
def test_country_appears_in_its_continent_in_requested_language(code, continent, language, name):
    assert country_continent(code) == continent
    assert country_name(code, language) == name
    assert (code, name) in country_options(continent, language)


@pytest.mark.parametrize(
    ("code", "zones"),
    [
        ("UA", {"Europe/Kyiv", "Europe/Simferopol"}),
        ("JP", {"Asia/Tokyo"}),
        ("KE", {"Africa/Nairobi"}),
        ("US", {"America/New_York", "America/Los_Angeles", "Pacific/Honolulu"}),
        ("CA", {"America/Toronto", "America/Vancouver"}),
        ("CL", {"America/Santiago", "America/Coyhaique", "Pacific/Easter"}),
        ("AU", {"Australia/Sydney", "Australia/Perth"}),
        ("PR", {"America/Puerto_Rico"}),
    ],
)
def test_country_timezones_include_distinct_iana_choices(code, zones):
    choices = country_timezones(code)
    assert zones.issubset(choices)
    assert len(choices) == len(set(choices))
    for choice in choices:
        assert ZoneInfo(choice).key == choice


def test_country_catalog_covers_iso_territories_once_per_language():
    assert set(CONTINENTS) == {"AF", "AN", "AS", "EU", "NA", "OC", "SA"}
    for language in ("en", "ru", "uk"):
        options = [
            (code, name)
            for continent in CONTINENTS
            for code, name in country_options(continent, language)
        ]
        assert len(options) == len(dict(options)) == 249
        assert all(name for _, name in options)


def test_country_without_iana_mapping_allows_manual_timezone():
    assert country_name("BV", "en") == "Bouvet Island"
    assert country_timezones("BV") == ()


@pytest.mark.parametrize("code", ["", "ZZ", "US-CA", "GB-ENG", "ſg"])
def test_invalid_country_codes_have_no_location(code):
    assert country_continent(code) is None
    assert country_timezones(code) == ()
    assert country_name(code, "en") == code


def test_country_lookup_uses_english_for_unknown_language():
    assert country_name("ua", "unsupported") == "Ukraine"
    assert ("UA", "Ukraine") in country_options("EU", "unsupported")
    assert country_options("ZZ", "en") == []
