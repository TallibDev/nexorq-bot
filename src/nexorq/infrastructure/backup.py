"""Local, data-only MVP backups; restoration never replaces an existing database."""

import hashlib
import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    delete,
    func,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker

from nexorq.domain.models import Audit, Base, Deletion, Delivery, SystemState, User, utcnow
from nexorq.infrastructure.database import create_database_engine
from nexorq.infrastructure.settings import Settings

FORMAT = "nexorq-json-backup"
FORMAT_VERSION = 1
SCHEMA_REVISION = "0002_article_content"
_LEGACY_REVISION = "0001_mvp"
_LEGACY_DEFAULTS = {
    "articles": {"full_text": None, "image_url": None, "image_credit": None},
    "users": {
        "continent": None,
        "country_code": None,
        "language": "ru",
        "onboarding_complete": True,
    },
}
VERSION_TABLE = Table(
    "alembic_version", MetaData(), Column("version_num", String(32), primary_key=True)
)


class BackupError(ValueError):
    """A safe diagnostic that does not contain database credentials or file contents."""


def _utc_datetime(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Expected an ISO timestamp")
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Timestamp must include a timezone")
    return result.astimezone(UTC)


def _json_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value: str):
    raise ValueError("Non-finite JSON number")


def _load_json(value: str):
    return json.loads(value, object_pairs_hook=_json_object, parse_constant=_reject_constant)


def _read_journal(path: Path) -> dict[str, datetime]:
    records = {}
    try:
        with Path(path).open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                record = _load_json(line)
                if not isinstance(record, dict) or set(record) != {"user_hash", "deleted_at"}:
                    raise ValueError
                fingerprint = record["user_hash"]
                if not isinstance(fingerprint, str) or not re.fullmatch(
                    r"[a-f0-9]{64}", fingerprint
                ):
                    raise ValueError
                deleted_at = _utc_datetime(record["deleted_at"])
                records[fingerprint] = max(records.get(fingerprint, deleted_at), deleted_at)
    except (OSError, UnicodeError, ValueError, TypeError, RecursionError):
        raise BackupError(
            "A readable, valid deletion journal is required; replay was aborted"
        ) from None
    return records


def _decode_row(table: Table, row: dict, columns: set[str], defaults: dict) -> dict:
    if not isinstance(row, dict) or row.keys() != columns:
        raise ValueError
    result = {**row, **defaults}
    for column in table.columns:
        value = result[column.name]
        if value is None:
            if not column.nullable:
                raise ValueError
        elif isinstance(column.type, DateTime):
            result[column.name] = _utc_datetime(value)
        elif isinstance(column.type, Boolean):
            if type(value) is not bool:
                raise ValueError
        elif isinstance(column.type, Integer):
            if type(value) is not int:
                raise ValueError
        elif isinstance(column.type, String):
            if not isinstance(value, str) or (
                column.type.length is not None and len(value) > column.type.length
            ):
                raise ValueError
        elif isinstance(column.type, JSON):
            expected = dict if column.name in {"data", "value"} else list
            if not isinstance(value, expected):
                raise ValueError
        else:
            raise ValueError("Unsupported schema column")
    return result


def _read_snapshot(path: Path) -> dict[str, list[dict]]:
    try:
        snapshot = _load_json(Path(path).read_text(encoding="utf-8"))
        if not isinstance(snapshot, dict) or set(snapshot) != {
            "format",
            "format_version",
            "schema_revision",
            "created_at",
            "tables",
        }:
            raise ValueError
        if (
            snapshot["format"] != FORMAT
            or type(snapshot["format_version"]) is not int
            or snapshot["format_version"] != FORMAT_VERSION
            or snapshot["schema_revision"] not in (SCHEMA_REVISION, _LEGACY_REVISION)
        ):
            raise ValueError
        _utc_datetime(snapshot["created_at"])
        tables = snapshot["tables"]
        if not isinstance(tables, dict) or set(tables) != set(Base.metadata.tables):
            raise ValueError
        result = {}
        for table in Base.metadata.sorted_tables:
            defaults = (
                _LEGACY_DEFAULTS.get(table.name, {})
                if snapshot["schema_revision"] == _LEGACY_REVISION
                else {}
            )
            columns = [column.name for column in table.columns if column.name not in defaults]
            manifest = tables[table.name]
            if not isinstance(manifest, dict) or set(manifest) != {"columns", "row_count", "rows"}:
                raise ValueError
            if (
                manifest["columns"] != columns
                or not isinstance(manifest["rows"], list)
                or type(manifest["row_count"]) is not int
                or manifest["row_count"] != len(manifest["rows"])
            ):
                raise ValueError
            expected = set(columns)
            result[table.name] = [
                _decode_row(table, row, expected, defaults) for row in manifest["rows"]
            ]
        return result
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, RecursionError):
        raise BackupError("Invalid backup snapshot, format or schema revision") from None


def _write_snapshot(output: Path, snapshot: dict) -> None:
    temporary = None
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output.parent,
            prefix=".nexorq-backup-",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump(snapshot, stream, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        # Publishing a completed file through an exclusive hard link is atomic on local NTFS/POSIX.
        # Unlike replace/rename, it cannot overwrite an earlier or concurrently created backup.
        os.link(temporary, output)
    except FileExistsError:
        raise BackupError("Backup output already exists; choose a new file") from None
    except (OSError, ValueError):
        raise BackupError("Cannot write backup to the chosen local directory") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


async def backup_database(settings: Settings, output: Path) -> None:
    """Write a new, data-only JSON snapshot using one read-only repeatable-read transaction."""
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise BackupError("Backup output already exists; choose a new file")
    engine = create_database_engine(settings)
    snapshot = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "schema_revision": SCHEMA_REVISION,
        "created_at": utcnow().isoformat(),
        "tables": {},
    }
    try:
        async with engine.connect() as connection:
            connection = await connection.execution_options(isolation_level="REPEATABLE READ")
            async with connection.begin():
                await connection.execute(text("SET TRANSACTION READ ONLY"))
                revisions = (
                    await connection.execute(select(VERSION_TABLE.c.version_num))
                ).scalars()
                if list(revisions) != [SCHEMA_REVISION]:
                    raise BackupError("Backup requires the current MVP schema revision")
                for table in Base.metadata.sorted_tables:
                    rows = (
                        await connection.execute(select(table).order_by(*table.primary_key.columns))
                    ).mappings()
                    encoded = [
                        {
                            key: value.astimezone(UTC).isoformat()
                            if isinstance(value, datetime)
                            else value
                            for key, value in row.items()
                        }
                        for row in rows
                    ]
                    snapshot["tables"][table.name] = {
                        "columns": [column.name for column in table.columns],
                        "row_count": len(encoded),
                        "rows": encoded,
                    }
        _write_snapshot(output, snapshot)
    except SQLAlchemyError:
        raise BackupError("Database backup failed; check local PostgreSQL and migrations") from None
    finally:
        await engine.dispose()


async def _apply_deletions(
    connection: AsyncConnection | AsyncSession, records: dict[str, datetime]
) -> int:
    for fingerprint, deleted_at in records.items():
        statement = insert(Deletion).values(user_hash=fingerprint, deleted_at=deleted_at)
        await connection.execute(
            statement.on_conflict_do_update(
                index_elements=[Deletion.user_hash],
                set_={
                    "deleted_at": func.greatest(Deletion.deleted_at, statement.excluded.deleted_at)
                },
            )
        )
    # Keep the newest tombstones already present in the snapshot as well.
    latest = dict((await connection.execute(select(Deletion.user_hash, Deletion.deleted_at))).all())
    users = (
        await connection.execute(select(User.telegram_id, User.created_at).with_for_update())
    ).all()
    removed = 0
    for user_id, created_at in users:
        cutoff = latest.get(hashlib.sha256(str(user_id).encode()).hexdigest())
        if cutoff is not None and created_at <= cutoff:
            deleted = await connection.scalar(
                delete(User)
                .where(User.telegram_id == user_id, User.created_at <= cutoff)
                .returning(User.telegram_id)
            )
            await connection.execute(
                update(Audit)
                .where(Audit.actor_id == user_id, Audit.created_at <= cutoff)
                .values(actor_id=0)
            )
            removed += deleted is not None
    return removed


async def apply_deletion_journal(
    sessions: async_sessionmaker[AsyncSession], journal_path: Path
) -> int:
    """Validate the whole independent journal, then atomically remove pre-deletion accounts."""
    records = _read_journal(journal_path)
    try:
        async with sessions.begin() as session:
            return await _apply_deletions(session, records)
    except SQLAlchemyError:
        raise BackupError("Deletion journal replay failed; keep delivery stopped") from None


def _destination_url(settings: Settings, destination_url: str) -> URL:
    try:
        destination = make_url(destination_url)
        source = settings.get_database_url()
        if (
            destination.drivername != "postgresql+psycopg"
            or destination.host not in {"127.0.0.1", "localhost", "::1"}
            or (destination.host, destination.port or 5432) != (source.host, source.port or 5432)
            or destination.username != source.username
            or destination.database == source.database
            or not re.fullmatch(r"nexorq_restore_[a-z0-9_]{1,40}", destination.database or "")
            or destination.query
        ):
            raise ValueError
        return destination
    except (ValueError, TypeError, SQLAlchemyError):
        raise BackupError(
            "Restore requires a new local nexorq_restore_* database on the source PostgreSQL"
        ) from None


async def _create_destination(destination: URL) -> None:
    admin_settings = Settings(
        database_url=destination.set(database="postgres").render_as_string(hide_password=False),
        bot_token=None,
        _env_file=None,
    )
    engine = create_database_engine(admin_settings).execution_options(isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            exists = await connection.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname = :name)"),
                {"name": destination.database},
            )
            if exists:
                raise BackupError("Restore destination already exists; choose a new database")
            # The name has passed the fixed ASCII allowlist above; no file-supplied SQL is run.
            await connection.execute(
                text(f'CREATE DATABASE "{destination.database}" TEMPLATE template0')
            )
    finally:
        await engine.dispose()


async def restore_database(
    settings: Settings, backup: Path, *, destination_url: str, journal_path: Path
) -> int:
    """Create an unused dedicated database, restore data and replay privacy deletions before use.

    Returns the number of removed accounts. Delivery remains paused. On failure the new
    database is kept for inspection, with its data transaction rolled back; it is never dropped.
    """
    destination = _destination_url(settings, destination_url)
    tables = _read_snapshot(backup)
    records = _read_journal(journal_path)
    restore_settings = Settings(
        database_url=destination.render_as_string(hide_password=False),
        bot_token=None,
        _env_file=None,
    )
    engine = create_database_engine(restore_settings)
    try:
        await _create_destination(destination)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            await connection.run_sync(VERSION_TABLE.create)
            await connection.execute(VERSION_TABLE.insert().values(version_num=SCHEMA_REVISION))
            for table in Base.metadata.sorted_tables:
                if tables[table.name]:
                    await connection.execute(table.insert(), tables[table.name])
                column = table.autoincrement_column
                if column is not None:
                    maximum = await connection.scalar(select(func.max(column)))
                    sequence = await connection.scalar(
                        select(func.pg_get_serial_sequence(table.name, column.name))
                    )
                    await connection.execute(
                        select(
                            func.setval(
                                sequence,
                                max(1, maximum or 1),
                                maximum is not None,
                            )
                        )
                    )
            # Work that was pending at snapshot time may already have been sent since then.
            await connection.execute(
                update(Delivery).where(Delivery.status == "pending").values(status="cancelled")
            )
            await connection.execute(
                update(Delivery).where(Delivery.status == "sending").values(status="unknown")
            )
            await connection.execute(
                insert(SystemState)
                .values(key="delivery", value={"paused": True})
                .on_conflict_do_update(
                    index_elements=[SystemState.key], set_={"value": {"paused": True}}
                )
            )
            return await _apply_deletions(connection, records)
    except SQLAlchemyError:
        raise BackupError(
            "Restore failed; keep delivery stopped and use a new destination"
        ) from None
    finally:
        await engine.dispose()
