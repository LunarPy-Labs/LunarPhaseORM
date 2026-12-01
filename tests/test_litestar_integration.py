"""lunarphase.integrations.litestar: LunarPhasePlugin and get_or_404."""
from contextlib import asynccontextmanager
from datetime import datetime
from typing import List

import pytest
import pytest_asyncio

litestar = pytest.importorskip("litestar")
pytest.importorskip("pydantic")

from litestar import Litestar, delete, get, patch  # noqa: E402
from litestar.exceptions import HTTPException, ImproperlyConfiguredException  # noqa: E402
from litestar.testing import AsyncTestClient  # noqa: E402

from lunarphase import DateTimeField, Model, StringField, create_engine  # noqa: E402
from lunarphase.core.uow import UnitOfWork, current_unit_of_work  # noqa: E402
from lunarphase.integrations.litestar import LunarPhasePlugin, get_or_404, get_unit_of_work  # noqa: E402
from lunarphase.migrations.diff import MigrationDiff  # noqa: E402

# The handlers use the parameter style every Litestar 2.x accepts; recent
# releases prefer explicit markers (FromPath, JSONBody, ...) and warn.
pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning:litestar")


class LtAuthor(Model):
    __tablename__ = "lt_authors"
    name = StringField(nullable=False)
    joined = DateTimeField(default=lambda: datetime(2026, 1, 2, 3, 4, 5))


LtAuthorOut = LtAuthor.to_pydantic()
LtAuthorPatch = LtAuthor.to_pydantic("update")


@pytest_asyncio.fixture
async def engine():
    engine = create_engine("sqlite:///:memory:")
    for sql in (await MigrationDiff.generate_diff([LtAuthor]))[0]:
        await engine.execute(sql)
    for name in ("Ada", "Bob"):
        await LtAuthor.create(name=name)
    yield engine


async def stored_names(engine):
    return [r["name"] for r in await engine.fetch_all("SELECT name FROM lt_authors ORDER BY id")]


@get("/authors")
async def list_authors() -> List[LtAuthorOut]:
    return await LtAuthor.query().order_by("id").all()  # model instances serialize directly


@patch("/authors/{author_id:int}")
async def rename(author_id: int, data: LtAuthorPatch, uow: UnitOfWork) -> LtAuthorOut:
    assert uow is current_unit_of_work()
    author = await get_or_404(LtAuthor, author_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(author, key, value)
    if author.name == "conflict":
        raise HTTPException(status_code=409)  # after the change: rolled back
    return author


@delete("/authors/{author_id:int}")
async def remove(author_id: int, uow: UnitOfWork) -> None:
    uow.register_deleted(await get_or_404(LtAuthor, author_id))


def make_app(**plugin_options):
    return Litestar([list_authors, rename, remove], plugins=[LunarPhasePlugin(**plugin_options)])


@pytest.mark.asyncio
async def test_requests_commit_roll_back_and_serialize_models(engine):
    async with AsyncTestClient(app=make_app()) as client:
        response = await client.get("/authors")
        assert response.status_code == 200
        assert response.json() == [
            {"id": 1, "name": "Ada", "joined": "2026-01-02T03:04:05"},
            {"id": 2, "name": "Bob", "joined": "2026-01-02T03:04:05"},
        ]

        response = await client.patch("/authors/1", json={"name": "Ada L."})
        assert response.status_code == 200 and response.json()["name"] == "Ada L."
        assert await stored_names(engine) == ["Ada L.", "Bob"]

        assert (await client.patch("/authors/1", json={"name": "conflict"})).status_code == 409
        assert (await client.patch("/authors/1", json={"name": None})).status_code == 400  # NOT NULL, rejected by the schema
        response = await client.patch("/authors/9", json={"name": "x"})
        assert response.status_code == 404 and response.json()["detail"] == "LtAuthor not found"
        assert await stored_names(engine) == ["Ada L.", "Bob"]

        assert (await client.delete("/authors/2")).status_code == 204
        assert await stored_names(engine) == ["Ada L."]


@pytest.mark.asyncio
async def test_failed_commit_returns_500(engine):
    @patch("/authors/{author_id:int}/clear")
    async def clear(author_id: int) -> None:
        (await get_or_404(LtAuthor, author_id)).name = None  # NOT NULL: the commit fails

    app = Litestar([clear], plugins=[LunarPhasePlugin()])
    # The error is re-raised after the 500 is sent, for the server's log (the
    # test client then builds its own empty 500; uvicorn sends ours).
    async with AsyncTestClient(app=app, raise_server_exceptions=False) as client:
        assert (await client.patch("/authors/1/clear")).status_code == 500
        assert await stored_names(engine) == ["Ada", "Bob"]  # before shutdown closes the in-memory database


@pytest.mark.asyncio
async def test_engine_is_up_for_all_lifespan_hooks():
    events = []

    class FakeEngine:
        async def connect(self):
            events.append("engine connect")

        async def disconnect(self):
            events.append("engine disconnect")

    @asynccontextmanager
    async def app_lifespan(app):
        events.append("lifespan enter")
        yield
        events.append("lifespan exit")

    app = Litestar(
        [list_authors],
        lifespan=[app_lifespan],
        on_startup=[lambda: events.append("on_startup")],
        on_shutdown=[lambda: events.append("on_shutdown")],
        plugins=[LunarPhasePlugin(FakeEngine())],
    )
    async with AsyncTestClient(app=app):
        events.append("serving")
    assert events == ["engine connect", "lifespan enter", "on_startup", "serving",
                      "lifespan exit", "on_shutdown", "engine disconnect"]


def test_dependency_key_options():
    async def something() -> int:
        return 1

    with pytest.raises(ImproperlyConfiguredException, match="dependency named 'uow'"):
        Litestar([list_authors], dependencies={"uow": something}, plugins=[LunarPhasePlugin()])
    app = Litestar([list_authors], plugins=[LunarPhasePlugin(dependency_key="session")])
    assert "session" in app.dependencies and "uow" not in app.dependencies
    assert "uow" not in Litestar([list_authors], plugins=[LunarPhasePlugin(dependency_key=None)]).dependencies


@pytest.mark.asyncio
async def test_unit_of_work_dependency_needs_the_plugin():
    with pytest.raises(RuntimeError, match="LunarPhasePlugin"):
        await get_unit_of_work()


def test_openapi_uses_the_generated_schemas():
    schema = make_app().openapi_schema.to_schema()
    names = set(schema["components"]["schemas"])
    assert any("LtAuthorUpdate" in name for name in names), names
    assert any(name.endswith("LtAuthor") for name in names), names
