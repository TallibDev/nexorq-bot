from nexorq.infrastructure.runtime import new_event_loop


def pytest_asyncio_loop_factories(config, item):
    return {"application": new_event_loop}
