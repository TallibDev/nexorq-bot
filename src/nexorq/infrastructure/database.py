from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from nexorq.infrastructure.settings import Settings


def create_database_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        settings.get_database_url(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
        hide_parameters=True,
    )
