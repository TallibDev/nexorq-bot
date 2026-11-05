import pytest


@pytest.mark.asyncio
async def test_health_returns_safe_failure_when_engine_cannot_be_created(monkeypatch):
    from nexorq.infrastructure import health
    from nexorq.infrastructure.settings import Settings

    def unavailable(_settings):
        raise RuntimeError("fixture-password-should-never-be-returned")

    monkeypatch.setattr(health, "create_database_engine", unavailable)
    report = await health.check_health(
        Settings(database_url="postgresql+psycopg://u:p@127.0.0.1/db", _env_file=None)
    )
    assert report.to_dict() == {"service": "NEXORQ", "status": "error", "database": "unavailable"}
    assert not report.ok
