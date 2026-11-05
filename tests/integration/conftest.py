import os
import uuid

import pytest
from sqlalchemy.schema import CreateSchema, DropSchema


@pytest.fixture
def database_settings():
    from nexorq.infrastructure.settings import Settings

    url = os.getenv("NEXORQ_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set NEXORQ_TEST_DATABASE_URL to a dedicated local test PostgreSQL")
    return Settings(database_url=url, bot_token=None, _env_file=None)


@pytest.fixture
async def mvp_store(database_settings):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from nexorq.domain.models import Base
    from nexorq.domain.store import Store
    from nexorq.infrastructure.database import create_database_engine

    schema = "nexorq_test_" + uuid.uuid4().hex
    engine = create_database_engine(database_settings)
    isolated_engine = engine.execution_options(schema_translate_map={None: schema})
    try:
        async with engine.begin() as connection:
            await connection.execute(CreateSchema(schema))
        async with isolated_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield Store(async_sessionmaker(isolated_engine, expire_on_commit=False))
    finally:
        async with engine.begin() as connection:
            await connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        await engine.dispose()


@pytest.fixture
def mvp_session_factory(mvp_store):
    return mvp_store.sessions
