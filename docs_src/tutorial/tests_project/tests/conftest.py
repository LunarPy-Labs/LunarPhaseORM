import os

import httpx
import pytest

# Tests get their own database. Set it before importing main.py,
# which creates its engine from this variable.
os.environ["LUNARPHASE_DATABASE_URL"] = "sqlite:///test.db"

from lunarphase import MigrationRunner  # noqa: E402

import main  # noqa: E402


@pytest.fixture
async def client():
    await MigrationRunner().fresh()  # empty tables: every test starts clean
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await main.engine.disconnect()
