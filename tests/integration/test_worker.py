import asyncio

import pytest

pytestmark = pytest.mark.integration


async def test_worker_stops_when_shutdown_is_requested(
    database_settings, caplog, mvp_store, monkeypatch
):
    from nexorq.bootstrap.worker import run_worker
    from nexorq.news.service import NewsService

    async def offline_collection(self):
        return {"added": 0, "errors": 0}

    monkeypatch.setattr(NewsService, "collect_once", offline_collection)

    stop = asyncio.Event()

    async def request_shutdown():
        await asyncio.sleep(0.15)
        stop.set()

    with caplog.at_level("INFO"):
        await asyncio.wait_for(
            asyncio.gather(
                run_worker(database_settings, stop_event=stop, store=mvp_store), request_shutdown()
            ),
            timeout=10,
        )
    assert any(record.getMessage() == "worker_stopped" for record in caplog.records)
