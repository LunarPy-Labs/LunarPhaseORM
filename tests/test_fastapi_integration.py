"""lunarphase.integrations.fastapi, and the example app in examples/fastapi_app.py."""
import importlib.util
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import pytest_asyncio

fastapi = pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")

from fastapi import FastAPI, HTTPException, Request  # noqa: E402

from lunarphase import Model, StringField, create_engine  # noqa: E402
from lunarphase.core.uow import current_unit_of_work  # noqa: E402
from lunarphase.integrations.fastapi import UnitOfWorkDep, get_or_404, get_unit_of_work, setup  # noqa: E402
from lunarphase.migrations.diff import MigrationDiff  # noqa: E402

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "fastapi_app.py"


class FaAuthor(Model):
    __tablename__ = "fa_authors"
    name = StringField(nullable=False)


@pytest_asyncio.fixture
async def engine():
    engine = create_engine("sqlite:///:memory:")
    for sql in (await MigrationDiff.generate_diff([FaAuthor]))[0]:
        await engine.execute(sql)
    await FaAuthor.create(name="Ada")
    yield engine


def client(app):
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def stored_names(engine):
    return [r["name"] for r in await engine.fetch_all("SELECT name FROM fa_authors ORDER BY id")]


@pytest.mark.asyncio
async def test_requests_commit_or_roll_back(engine):
    app = setup(FastAPI(), manage_engine=False)
    seen = {}

    @app.patch("/authors/{author_id}")
    async def rename(author_id: int, request: Request, uow: UnitOfWorkDep):
        seen["same_uow"] = uow is current_unit_of_work()
        author = await get_or_404(FaAuthor, author_id)
        author.name = request.query_params["name"]
        if "conflict" in request.query_params:
            raise HTTPException(409)
        return {"name": author.name}

    async with client(app) as http:
        response = await http.patch("/authors/1", params={"name": "Ada L."})
        assert response.status_code == 200 and response.json() == {"name": "Ada L."}
        assert seen["same_uow"] is True
        assert (await http.patch("/authors/1", params={"name": "x", "conflict": 1})).status_code == 409
        assert (await http.patch("/authors/1", params={"name": ""})).status_code == 200
        response = await http.patch("/authors/2", params={"name": "y"})
        assert response.status_code == 404 and response.json() == {"detail": "FaAuthor not found"}
    assert await stored_names(engine) == [""]


@pytest.mark.asyncio
async def test_failed_commit_returns_500(engine):
    app = setup(FastAPI(), manage_engine=False)

    @app.post("/authors/{author_id}/clear")
    async def clear(author_id: int):
        (await get_or_404(FaAuthor, author_id)).name = None  # NOT NULL: the commit fails
        return {"ok": True}

    async with client(app) as http:
        response = await http.post("/authors/1/clear")
    assert response.status_code == 500
    assert await stored_names(engine) == ["Ada"]


@pytest.mark.asyncio
async def test_lifespan_order_state_and_opt_out():
    events = []

    class FakeEngine:
        async def connect(self):
            events.append("engine connect")

        async def disconnect(self):
            events.append("engine disconnect")

    @asynccontextmanager
    async def app_lifespan(app):
        events.append("app startup")
        yield {"greeting": "hi"}
        events.append("app shutdown")

    app = setup(FastAPI(lifespan=app_lifespan), FakeEngine())
    async with app.router.lifespan_context(app) as state:
        assert state == {"greeting": "hi"}  # the app's lifespan state passes through
        events.append("serving")
    assert events == ["engine connect", "app startup", "serving", "app shutdown", "engine disconnect"]

    plain = FastAPI(lifespan=app_lifespan)
    original = plain.router.lifespan_context
    assert setup(plain, FakeEngine(), manage_engine=False).router.lifespan_context is original


@pytest.mark.asyncio
async def test_unit_of_work_dependency_needs_the_middleware():
    with pytest.raises(RuntimeError, match="setup"):
        await get_unit_of_work()


# --- the example app ---------------------------------------------------------------

def load_example():
    spec = importlib.util.spec_from_file_location("lunarphase_fastapi_example", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # creates its own in-memory SQLite engine
    return module


@pytest.mark.asyncio
async def test_example_crud_app():
    example = load_example()
    app = example.app
    async with app.router.lifespan_context(app), client(app) as http:
        response = await http.post("/authors", json={"name": "Ada", "email": "ada@example.com"})
        assert response.status_code == 201
        assert response.json() == {"id": 1, "name": "Ada", "email": "ada@example.com", "active": True}
        assert (await http.post("/authors", json={"name": "Bob", "active": False})).status_code == 201

        assert (await http.post("/authors", json={"email": "x@example.com"})).status_code == 422  # name missing
        assert (await http.post("/authors", json={"name": "x" * 256})).status_code == 422  # VARCHAR(255)

        assert [a["name"] for a in (await http.get("/authors")).json()] == ["Ada"]
        assert [a["name"] for a in (await http.get("/authors", params={"active": False})).json()] == ["Bob"]
        assert (await http.get("/authors", params={"limit": 0})).status_code == 422

        response = await http.patch("/authors/1", json={"email": None})
        assert response.status_code == 200 and response.json()["email"] is None
        assert (await http.get("/authors/1")).json() == {"id": 1, "name": "Ada", "email": None, "active": True}
        assert (await http.patch("/authors/1", json={"name": None})).status_code == 422  # NOT NULL
        assert (await http.patch("/authors/99", json={"name": "z"})).status_code == 404

        response = await http.delete("/authors/1")
        assert response.status_code == 204 and response.content == b""
        assert (await http.get("/authors/1")).status_code == 404

    schemas = app.openapi()["components"]["schemas"]
    assert {"Author", "AuthorCreate", "AuthorUpdate"} <= set(schemas)
    assert "id" not in schemas["AuthorCreate"]["properties"]
    assert schemas["Author"]["properties"]["name"]["maxLength"] == 255
