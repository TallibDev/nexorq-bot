import asyncio
import logging
from contextlib import AsyncExitStack

from aiogram import Bot
from sqlalchemy.ext.asyncio import async_sessionmaker

from nexorq.delivery.worker import DeliveryService
from nexorq.domain.store import Store
from nexorq.infrastructure.backup import apply_deletion_journal
from nexorq.infrastructure.database import create_database_engine
from nexorq.infrastructure.health import check_health
from nexorq.infrastructure.settings import Settings
from nexorq.news.service import NewsService

logger = logging.getLogger(__name__)


async def run_worker(
    settings: Settings, stop_event: asyncio.Event | None = None, *, store: Store | None = None
) -> None:
    stop = stop_event if stop_event is not None else asyncio.Event()
    async with AsyncExitStack() as stack:
        if not (await check_health(settings)).ok:
            raise RuntimeError("database_unavailable")
        if store is None:
            engine = create_database_engine(settings)
            stack.push_async_callback(engine.dispose)
            store = Store(
                async_sessionmaker(engine, expire_on_commit=False), settings.deletion_journal
            )
            await apply_deletion_journal(store.sessions, settings.deletion_journal)
        news = NewsService(store, settings.feed_interval)
        delivery = DeliveryService(store)
        bot = (
            await stack.enter_async_context(Bot(settings.bot_token.get_secret_value()))
            if settings.bot_token
            else None
        )
        logger.info("worker_started")
        try:
            while not stop.is_set():
                await news.collect_once()
                if bot is not None:
                    await delivery.tick(bot)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=settings.worker_interval)
                except TimeoutError:
                    pass
        finally:
            logger.info("worker_stopped")
