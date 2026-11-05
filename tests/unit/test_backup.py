import json
from pathlib import Path

import pytest

from nexorq.infrastructure.settings import Settings


def settings():
    return Settings(
        database_url="postgresql+psycopg://u:fixture-secret@127.0.0.1:1/nexorq",
        bot_token=None,
        _env_file=None,
    )


def empty_snapshot():
    from nexorq.domain.models import Base

    return {
        "format": "nexorq-json-backup",
        "format_version": 1,
        "schema_revision": "0002_article_content",
        "created_at": "2026-11-04T12:00:00+00:00",
        "tables": {
            table.name: {
                "columns": [column.name for column in table.columns],
                "row_count": 0,
                "rows": [],
            }
            for table in Base.metadata.sorted_tables
        },
    }


def write_snapshot(tmp_path, document=None):
    path = tmp_path / "backup.json"
    path.write_text(json.dumps(document or empty_snapshot()), encoding="utf-8")
    return path


async def test_backup_refuses_to_replace_an_existing_file_before_connecting(tmp_path):
    from nexorq.infrastructure.backup import BackupError, backup_database

    path = tmp_path / "precious.json"
    path.write_bytes(b"keep this backup")
    with pytest.raises(BackupError, match="exists"):
        await backup_database(settings(), path)
    assert path.read_bytes() == b"keep this backup"


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://u:fixture-secret@127.0.0.1:1/nexorq",
        "postgresql+psycopg://u:fixture-secret@127.0.0.1:1/postgres",
        "postgresql+psycopg://u:fixture-secret@127.0.0.1:1/nexorq_restore_bad;drop",
        "postgresql+psycopg://u:fixture-secret@other-host:1/nexorq_restore_safe",
        "postgresql+psycopg://u:fixture-secret@127.0.0.1:1/nexorq_restore_safe?dbname=nexorq",
        "sqlite:///nexorq_restore_safe",
        "malformed-fixture-secret",
    ],
)
async def test_restore_rejects_unsafe_destination_without_connecting(tmp_path, url):
    from nexorq.infrastructure.backup import BackupError, restore_database

    with pytest.raises(BackupError) as error:
        await restore_database(
            settings(),
            tmp_path / "absent.json",
            destination_url=url,
            journal_path=tmp_path / "absent.jsonl",
        )
    assert "fixture-secret" not in str(error.value)


@pytest.mark.parametrize(
    "change",
    [
        lambda snapshot: snapshot.update(schema_revision="future_revision"),
        lambda snapshot: snapshot.update(schema_revision="0001_mvp"),
        lambda snapshot: snapshot.update(format_version=2),
        lambda snapshot: snapshot["tables"].pop("users"),
        lambda snapshot: snapshot["tables"].update({"injected_sql": {}}),
        lambda snapshot: snapshot["tables"]["users"]["columns"].append("extra"),
        lambda snapshot: snapshot["tables"]["articles"]["columns"].remove("image_credit"),
        lambda snapshot: snapshot["tables"]["users"].update(row_count=1),
        lambda snapshot: snapshot["tables"]["users"].update(rows=[{"telegram_id": 42}]),
    ],
)
async def test_restore_validates_snapshot_before_creating_database(tmp_path, change):
    from nexorq.infrastructure.backup import BackupError, restore_database

    snapshot = empty_snapshot()
    change(snapshot)
    path = write_snapshot(tmp_path, snapshot)
    journal = tmp_path / "deletions.jsonl"
    journal.touch()
    with pytest.raises(BackupError, match="snapshot|schema|format"):
        await restore_database(
            settings(),
            path,
            destination_url="postgresql+psycopg://u:fixture-secret@127.0.0.1:1/nexorq_restore_test",
            journal_path=journal,
        )


async def test_restore_requires_a_separate_readable_deletion_journal(tmp_path):
    from nexorq.infrastructure.backup import BackupError, restore_database

    with pytest.raises(BackupError, match="journal"):
        await restore_database(
            settings(),
            write_snapshot(tmp_path),
            destination_url="postgresql+psycopg://u:fixture-secret@127.0.0.1:1/nexorq_restore_test",
            journal_path=tmp_path / "absent.jsonl",
        )


@pytest.mark.parametrize(
    "contents",
    [
        "not JSON\n",
        '{"user_hash":"bad", "deleted_at":"2026-11-04T12:00:00+00:00"}\n',
        json.dumps({"user_hash": "a" * 64, "deleted_at": "2026-11-04T12:00:00"}),
        json.dumps({"user_hash": "a" * 64, "deleted_at": "invalid-fixture-secret"}),
        json.dumps({"user_hash": "a" * 64, "deleted_at": "2026-11-04T12:00:00Z"}) + "\n{partial",
    ],
)
async def test_invalid_journal_is_rejected_before_any_database_changes(tmp_path, contents):
    from nexorq.infrastructure.backup import BackupError, apply_deletion_journal

    path = tmp_path / "deletions.jsonl"
    path.write_text(contents, encoding="utf-8")
    with pytest.raises(BackupError, match="journal") as error:
        await apply_deletion_journal(None, path)
    assert "fixture-secret" not in str(error.value)


async def test_missing_journal_is_not_treated_as_no_deletions(tmp_path):
    from nexorq.infrastructure.backup import BackupError, apply_deletion_journal

    with pytest.raises(BackupError, match="journal"):
        await apply_deletion_journal(None, Path(tmp_path / "missing.jsonl"))
