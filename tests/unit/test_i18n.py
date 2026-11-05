import pytest

from nexorq.telegram.i18n import normalize_language, tr


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("ru-RU", "ru"),
        ("uk-UA", "uk"),
        ("EN-us", "en"),
        ("en_GB", "en"),
        ("fr-FR", "ru"),
        ("ua", "ru"),
        ("", "ru"),
        (None, "ru"),
    ],
)
def test_normalize_telegram_locale(locale, expected):
    assert normalize_language(locale) == expected


@pytest.mark.parametrize(
    ("locale", "expected"),
    [("ru", "Настройки"), ("uk-UA", "Налаштування"), ("en-US", "Settings")],
)
def test_translate_settings_label(locale, expected):
    assert tr(locale, "Настройки") == expected


def test_translate_template_preserves_supplied_text():
    assert (
        tr("en", "Поиск в вашей ленте: {query}", query="Київ {2026}")
        == "Search your feed: Київ {2026}"
    )


def test_unknown_text_uses_russian_fallback():
    assert tr("uk", "Новый текст {name}", name="NEXORQ") == "Новый текст NEXORQ"


def test_templates_stay_literal_without_all_values():
    assert tr("en", "Страница {page} · показано {count}") == "Page {page} · showing {count}"
    assert tr("en", "Страница {page} · показано {count}", page=1) == (
        "Page {page} · showing {count}"
    )
