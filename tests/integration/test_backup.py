import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from nexorq.domain.models import (
    Article,
    Audit,
    Base,
    Conversation,
    Deletion,
    Delivery,
    Favorite,
    Receipt,
    Source,
    SystemState,
    User,
)
from nexorq.infrastructure.database import create_database_engine
from nexorq.infrastructure.settings import Settings

pytestmark = pytest.mark.integration


def journal_entry(user_id, when):
    return {
        "user_hash": hashlib.sha256(str(user_id).encode()).hexdigest(),
        "deleted_at": when.isoformat(),
    }


async def test_replay_removes_old_accounts_and_cascades_but_preserves_fresh_signups(
    mvp_store,
    tmp_path,
):
    from nexorq.infrastructure.backup import apply_deletion_journal

    deleted_at = datetime(2026, 11, 4, 12, tzinfo=UTC)
    old_id, fresh_id, unrelated_id = 84000001, 84000002, 84000003
    async with mvp_store.sessions.begin() as session:
        session.add_all(
            [
                User(telegram_id=old_id, chat_id=old_id, created_at=deleted_at),
                User(
                    telegram_id=fresh_id,
                    chat_id=fresh_id,
                    created_at=deleted_at + timedelta(microseconds=1),
                ),
                User(
                    telegram_id=unrelated_id,
                    chat_id=unrelated_id,
                    created_at=deleted_at - timedelta(days=1),
                ),
                Source(
                    key="backup-fixture",
                    name="Fixture",
                    url="https://example.org/rss",
                    category="science",
                ),
            ]
        )
        await session.flush()
        article = Article(
            source_key="backup-fixture",
            source_name="Fixture",
            title="Backup test",
            url="https://example.org/backup",
            fingerprint="b" * 64,
            category="science",
            published_at=deleted_at,
            fetched_at=deleted_at,
        )
        session.add(article)
        await session.flush()
        delivery = Delivery(
            user_id=old_id,
            slot_key="old-slot",
            kind="morning",
            revision=1,
            payload="old",
            due_at=deleted_at,
        )
        session.add(delivery)
        session.add(Favorite(user_id=old_id, article_id=article.id))
        session.add(
            Conversation(
                user_id=old_id,
                state="keywords",
                data={},
                expires_at=deleted_at + timedelta(minutes=30),
            )
        )
        await session.flush()
        session.add(Receipt(user_id=old_id, article_id=article.id, delivery_id=delivery.id))
        session.add(Audit(actor_id=old_id, action="source_toggle", created_at=deleted_at))
    journal = tmp_path / "deletions.jsonl"
    journal.write_text(
        "\n".join(
            json.dumps(journal_entry(identifier, deleted_at)) for identifier in (old_id, fresh_id)
        )
        + "\n",
        encoding="utf-8",
    )
    assert await apply_deletion_journal(mvp_store.sessions, journal) == 1
    assert await apply_deletion_journal(mvp_store.sessions, journal) == 0
    async with mvp_store.sessions() as session:
        assert await session.get(User, old_id) is None
        assert await session.get(User, fresh_id) is not None
        assert await session.get(User, unrelated_id) is not None
        for model in (Favorite, Conversation, Delivery, Receipt):
            assert (await session.execute(select(model))).first() is None
        assert await session.get(Article, article.id) is not None
        assert (await session.scalar(select(Audit))).actor_id == 0
        deletion = await session.get(Deletion, journal_entry(old_id, deleted_at)["user_hash"])
        assert deletion.deleted_at == deleted_at


@pytest.fixture
async def restore_database_pair(database_settings):
    """Only generated databases on the explicitly configured test PostgreSQL are removed."""
    root = database_settings.get_database_url()
    if root.database == "nexorq" or not root.database.endswith("test"):
        pytest.fail("Backup roundtrip requires a dedicated database whose name ends with test")
    source_name = "nexorq_restore_source_" + uuid.uuid4().hex[:16]
    target_name = "nexorq_restore_target_" + uuid.uuid4().hex[:16]
    admin = create_database_engine(database_settings).execution_options(
        isolation_level="AUTOCOMMIT"
    )
    source_settings = Settings(
        database_url=root.set(database=source_name).render_as_string(hide_password=False),
        bot_token=None,
        _env_file=None,
    )
    source_engine = create_database_engine(source_settings)
    target_settings = Settings(
        database_url=root.set(database=target_name).render_as_string(hide_password=False),
        bot_token=None,
        _env_file=None,
    )
    target_engine = create_database_engine(target_settings)
    try:
        async with admin.connect() as connection:
            await connection.execute(text(f'CREATE DATABASE "{source_name}" TEMPLATE template0'))
        async with source_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            await connection.execute(
                text("CREATE TABLE alembic_version (version_num varchar(32) PRIMARY KEY)")
            )
            await connection.execute(
                text("INSERT INTO alembic_version VALUES (:revision)"),
                {
                    "revision": "0002_article_content",
                },
            )
        yield source_settings, source_engine, target_settings, target_engine
    finally:
        await source_engine.dispose()
        await target_engine.dispose()
        async with admin.connect() as connection:
            for name in (source_name, target_name):
                assert name.startswith("nexorq_restore_") and name not in {root.database, "nexorq"}
                await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await admin.dispose()


@pytest.mark.parametrize("legacy", [False, True], ids=["current", "legacy"])
async def test_real_backup_restore_replays_external_journal_and_keeps_source_intact(
    restore_database_pair,
    tmp_path,
    legacy,
):
    from nexorq.infrastructure.backup import BackupError, backup_database, restore_database

    source_settings, source_engine, target_settings, target_engine = restore_database_pair
    sessions = async_sessionmaker(source_engine, expire_on_commit=False)
    deletion_time = datetime(2026, 11, 4, 12, tzinfo=UTC)
    removed, fresh, unrelated = 84000011, 84000012, 84000013
    async with sessions.begin() as session:
        session.add_all(
            [
                User(telegram_id=removed, chat_id=removed, created_at=deletion_time),
                User(
                    telegram_id=fresh,
                    chat_id=fresh,
                    created_at=deletion_time + timedelta(seconds=1),
                ),
                User(
                    telegram_id=unrelated,
                    chat_id=unrelated,
                    created_at=deletion_time,
                    continent="EU",
                    country_code="UA",
                    language="uk",
                    onboarding_complete=True,
                ),
                Source(
                    key="roundtrip",
                    name="Источник",
                    url="https://example.org/rss",
                    category="science",
                ),
            ]
        )
        await session.flush()
        article = Article(
            id=701,
            source_key="roundtrip",
            source_name="Источник",
            title="Восстановленная новость",
            summary="Краткий анонс",
            full_text="Первый абзац.\n\nВторой абзац.",
            image_url="https://www.nasa.gov/wp-content/uploads/2026/11/spacecraft.jpg",
            image_credit="NASA",
            url="https://example.org/restore",
            fingerprint="c" * 64,
            category="science",
            published_at=deletion_time,
            fetched_at=deletion_time,
        )
        session.add(article)
        await session.flush()
        session.add_all(
            [
                Favorite(user_id=removed, article_id=article.id),
                Favorite(user_id=unrelated, article_id=article.id),
                Delivery(
                    id=901,
                    user_id=unrelated,
                    slot_key="pending-slot",
                    kind="morning",
                    revision=1,
                    article_ids=[701],
                    payload="digest",
                    status="pending",
                    due_at=deletion_time,
                ),
                Delivery(
                    id=902,
                    user_id=unrelated,
                    slot_key="sending-slot",
                    kind="urgent",
                    revision=1,
                    article_ids=[701],
                    payload="digest",
                    status="sending",
                    due_at=deletion_time,
                ),
            ]
        )
    backup = tmp_path / "backup.json"
    await backup_database(source_settings, backup)
    document = json.loads(backup.read_text(encoding="utf-8"))
    assert document["schema_revision"] == "0002_article_content"
    assert document["tables"]["users"]["row_count"] == 3
    assert "fixture-secret" not in backup.read_text(encoding="utf-8")
    if legacy:
        document["schema_revision"] = "0001_mvp"
        for table, fields in (
            ("articles", ("full_text", "image_url", "image_credit")),
            ("users", ("continent", "country_code", "language", "onboarding_complete")),
        ):
            manifest = document["tables"][table]
            for field in fields:
                manifest["columns"].remove(field)
                for row in manifest["rows"]:
                    row.pop(field)
        backup.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    # These deletions happened after the snapshot; the independent journal is required.
    journal = tmp_path / "deletions.jsonl"
    journal.write_text(
        "\n".join(
            json.dumps(journal_entry(identifier, deletion_time)) for identifier in (removed, fresh)
        )
        + "\n",
        encoding="utf-8",
    )
    async with sessions.begin() as session:
        await session.execute(delete(User).where(User.telegram_id == removed))
    destination = target_settings.database_url.get_secret_value()
    assert (
        await restore_database(
            source_settings, backup, destination_url=destination, journal_path=journal
        )
        == 1
    )
    restored_sessions = async_sessionmaker(target_engine, expire_on_commit=False)
    async with restored_sessions.begin() as session:
        assert await session.get(User, removed) is None
        assert await session.get(User, fresh) is not None
        user = await session.get(User, unrelated)
        assert (user.continent, user.country_code, user.language) == (
            (None, None, "ru") if legacy else ("EU", "UA", "uk")
        )
        assert user.onboarding_complete is True
        assert await session.get(Favorite, (removed, 701)) is None
        assert await session.get(Favorite, (unrelated, 701)) is not None
        restored_article = await session.get(Article, 701)
        assert restored_article.title == "Восстановленная новость"
        assert restored_article.full_text == (None if legacy else article.full_text)
        assert restored_article.image_url == (None if legacy else article.image_url)
        assert restored_article.image_credit == (None if legacy else article.image_credit)
        assert (await session.get(SystemState, "delivery")).value["paused"] is True
        assert (await session.get(Delivery, 901)).status == "cancelled"
        assert (await session.get(Delivery, 902)).status == "unknown"
        assert await session.scalar(text("SELECT version_num FROM alembic_version")) == (
            "0002_article_content"
        )
        added = Article(
            source_key="roundtrip",
            source_name="Источник",
            title="Next article",
            url="https://example.org/next",
            fingerprint="d" * 64,
            category="science",
            published_at=deletion_time,
            fetched_at=deletion_time,
        )
        session.add(added)
        await session.flush()
        assert added.id > 701
    with pytest.raises(BackupError, match="exists"):
        await restore_database(
            source_settings, backup, destination_url=destination, journal_path=journal
        )
    async with sessions() as session:
        assert await session.get(User, fresh) is not None
        assert (await session.get(Delivery, 901)).status == "pending"
