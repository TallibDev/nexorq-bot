import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]


def invoke(*args, database_url="invalid-fixture-secret"):
    environment = {key: value for key, value in os.environ.items() if not key.startswith("NEXORQ_")}
    environment["NEXORQ_DATABASE_URL"] = database_url
    environment["PYTHONPATH"] = str(ROOT / "src")
    environment["PYTHONIOENCODING"] = "utf-8"
    with TemporaryDirectory(prefix="nexorq-cli-test-") as working_directory:
        return subprocess.run(
            [sys.executable, "-m", "nexorq", *args],
            cwd=working_directory,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )


def test_check_rejects_configuration_without_echoing_its_value():
    result = invoke("check")
    assert result.returncode == 2
    assert "invalid-fixture-secret" not in result.stdout + result.stderr
    assert "NEXORQ_DATABASE_URL" in result.stderr


def test_bot_requires_token_before_any_external_connection():
    result = invoke("bot", database_url="postgresql+psycopg://u:p@127.0.0.1:1/db")
    assert result.returncode == 2
    assert "NEXORQ_BOT_TOKEN" in result.stderr


def test_help_does_not_require_secrets_or_a_database():
    result = invoke("--help")
    assert result.returncode == 0
    assert "check" in result.stdout
    assert "worker" in result.stdout


def test_cli_tests_ignore_credentials_in_project_dotenv(monkeypatch, tmp_path):
    shutil.copytree(ROOT / "src", tmp_path / "src")
    (tmp_path / ".env").write_text(
        "NEXORQ_BOT_TOKEN=123456789:synthetic-token-for-tests-only-abcde\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    result = invoke("bot", database_url="postgresql+psycopg://u:p@127.0.0.1:1/db")
    assert result.returncode == 2
    assert "NEXORQ_BOT_TOKEN" in result.stderr


def test_check_returns_safe_failure_for_unavailable_database():
    result = invoke(
        "check", database_url="postgresql+psycopg://u:private-fixture-password@127.0.0.1:1/db"
    )
    assert result.returncode == 1
    assert '"database": "unavailable"' in result.stdout
    assert "private-fixture-password" not in result.stdout + result.stderr
