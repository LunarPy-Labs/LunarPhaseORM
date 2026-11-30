import pytest_asyncio

from lunarphase.db import engine as engine_module


@pytest_asyncio.fixture(autouse=True)
async def _close_default_engine():
    """Close and unset the global engine after every test.

    Tests must not leak engines (and their open connections) into each other.
    """
    yield
    engine = engine_module._peek_engine()
    engine_module.set_engine(None)
    if engine is not None:
        await engine.disconnect()
