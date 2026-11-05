import pytest
from sqlalchemy import text

pytestmark = pytest.mark.integration


async def test_health_executes_real_postgres_query(database_settings):
    from nexorq.infrastructure.health import check_health

    report = await check_health(database_settings)
    assert report.ok
    assert report.to_dict() == {"service": "NEXORQ", "status": "ok", "database": "ok"}


async def test_engine_can_commit_and_read_a_transaction(database_settings):
    from nexorq.infrastructure.database import create_database_engine

    engine = create_database_engine(database_settings)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("CREATE TEMP TABLE nexorq_probe (value integer)"))
            await connection.execute(text("INSERT INTO nexorq_probe VALUES (42)"))
        async with engine.connect() as connection:
            result = await connection.scalar(text("SELECT value FROM nexorq_probe"))
            assert result == 42
    finally:
        await engine.dispose()


async def test_health_reports_real_connection_refusal_without_credentials():
    from nexorq.infrastructure.health import check_health
    from nexorq.infrastructure.settings import Settings

    settings = Settings(
        database_url="postgresql+psycopg://u:do-not-return-this@127.0.0.1:1/nexorq",
        _env_file=None,
    )
    report = await check_health(settings)
    assert not report.ok
    assert "do-not-return-this" not in str(report.to_dict())
