from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import SimpleEventIsolation
from sqlalchemy.ext.asyncio import async_sessionmaker

from nexorq.domain.store import Store
from nexorq.infrastructure.backup import apply_deletion_journal
from nexorq.infrastructure.database import create_database_engine
from nexorq.infrastructure.health import check_health
from nexorq.infrastructure.settings import Settings
from nexorq.telegram.handlers import create_mvp_router


def create_dispatcher(store: Store, admin_ids: tuple[int, ...] = ()) -> Dispatcher:
    dispatcher = Dispatcher(events_isolation=SimpleEventIsolation())
    dispatcher.include_router(create_mvp_router(store, admin_ids))
    return dispatcher


async def run_bot(settings: Settings) -> None:
    if settings.bot_token is None:
        raise ValueError("NEXORQ_BOT_TOKEN is required")
    if not (await check_health(settings)).ok:
        raise RuntimeError("database_unavailable")
    engine = create_database_engine(settings)
    try:
        store = Store(async_sessionmaker(engine, expire_on_commit=False), settings.deletion_journal)
        await apply_deletion_journal(store.sessions, settings.deletion_journal)
        async with Bot(settings.bot_token.get_secret_value()) as bot:
            await create_dispatcher(store, settings.admin_ids).start_polling(
                bot, close_bot_session=False
            )
    finally:
        await engine.dispose()
