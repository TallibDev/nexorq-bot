import pytest
from pydantic import ValidationError

DATABASE_URL = "postgresql+psycopg://nexorq:fixture-password@127.0.0.1:54329/nexorq"


def test_settings_require_database_url(monkeypatch, tmp_path):
    from nexorq.infrastructure.settings import Settings

    monkeypatch.delenv("NEXORQ_DATABASE_URL", raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("url", ["", "sqlite:///local.db", "postgresql://u:p@host/db"])
def test_settings_reject_unsupported_database_url(url):
    from nexorq.infrastructure.settings import Settings

    with pytest.raises(ValidationError):
        Settings(database_url=url, _env_file=None)


def test_settings_read_dotenv_but_environment_wins(monkeypatch, tmp_path):
    from nexorq.infrastructure.settings import Settings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NEXORQ_DATABASE_URL", raising=False)
    (tmp_path / ".env").write_text(
        f"NEXORQ_DATABASE_URL={DATABASE_URL}\nNEXORQ_LOG_LEVEL=WARNING\n", encoding="utf-8"
    )
    monkeypatch.setenv("NEXORQ_LOG_LEVEL", "ERROR")
    settings = Settings()
    assert settings.log_level == "ERROR"
    assert settings.get_database_url().database == "nexorq"


def test_settings_hide_credentials_in_repr_and_validation_errors():
    from nexorq.infrastructure.settings import Settings

    token = "123456789:synthetic-token-for-tests-only-abcde"
    settings = Settings(database_url=DATABASE_URL, bot_token=token, _env_file=None)
    assert "fixture-password" not in repr(settings)
    assert token not in repr(settings)
    assert "fixture-password" not in str(settings.get_database_url())
    with pytest.raises(ValidationError) as error:
        Settings(database_url="invalid-with-fixture-password", _env_file=None)
    assert "fixture-password" not in str(error.value)


def test_empty_bot_token_is_allowed_for_worker_and_health():
    from nexorq.infrastructure.settings import Settings

    settings = Settings(database_url=DATABASE_URL, bot_token="", _env_file=None)
    assert settings.bot_token is None


def test_invalid_bot_token_is_rejected_without_leaking_it():
    from nexorq.infrastructure.settings import Settings

    with pytest.raises(ValidationError) as error:
        Settings(database_url=DATABASE_URL, bot_token="invalid-sensitive-token", _env_file=None)
    assert "invalid-sensitive-token" not in str(error.value)
