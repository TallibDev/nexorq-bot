import asyncio
from dataclasses import dataclass

from sqlalchemy import text

from nexorq.infrastructure.database import create_database_engine
from nexorq.infrastructure.settings import Settings


@dataclass(frozen=True)
class HealthReport:
    ok: bool

    def to_dict(self) -> dict[str, str]:
        return {
            "service": "NEXORQ",
            "status": "ok" if self.ok else "error",
            "database": "ok" if self.ok else "unavailable",
        }


async def check_health(settings: Settings) -> HealthReport:
    engine = None
    try:
        async with asyncio.timeout(8):
            engine = create_database_engine(settings)
            async with engine.connect() as connection:
                return HealthReport(await connection.scalar(text("SELECT 1")) == 1)
    except Exception:
        return HealthReport(False)
    finally:
        if engine is not None:
            await engine.dispose()
