"""lunarphase.integrations.sanic: setup() and get_or_404.

sanic-testing's ASGI client runs the server start / stop listeners around
every request, which would close the in-memory database between requests,
so the request tests use manage_engine=False.
"""
import itertools

import pytest
import pytest_asyncio

pytest.importorskip("sanic")
pytest.importorskip("sanic_testing")

from sanic import Sanic, json, text  # noqa: E402
from sanic.exceptions import SanicException  # noqa: E402
from sanic_testing.testing import SanicASGITestClient  # noqa: E402

from lunarphase import IntegerField, Model, StringField, create_engine  # noqa: E402
from lunarphase.core.uow import current_unit_of_work  # noqa: E402
from lunarphase.integrations.sanic import get_or_404, setup  # noqa: E402
from lunarphase.migrations.diff import MigrationDiff  # noqa: E402

_names = itertools.count()


class SnAuthor(Model):
    __tablename__ = "sn_authors"
    name = StringField(nullable=False)
    visits = IntegerField(default=0)


@pytest_asyncio.fixture
async def engine():
    engine = create_engine("sqlite:///:memory:")
    for sql in (await MigrationDiff.generate_diff([SnAuthor]))[0]:
        await engine.execute(sql)
    for name in ("Ada", "Bob"):
        await SnAuthor.create(name=name)
    yield engine


def new_app(**options):
    app = Sanic(f"lunarphase_test_{next(_names)}")
    return setup(app, **options)


async def stored(engine, column="name"):
    return [r[column] for r in await engine.fetch_all(f"SELECT {column} FROM sn_authors ORDER BY id")]


@pytest.mark.asyncio
async def test_requests_commit_or_roll_back(engine):
    app = new_app(manage_engine=False)
    seen = {}

    @app.patch("/authors/<author_id:int>")
    async def rename(request, author_id: int):
        seen["same_uow"] = request.ctx.uow is current_unit_of_work()
        author = await get_or_404(SnAuthor, author_id)
        author.name = request.json["name"]
        if request.json.get("conflict"):
            raise SanicException("conflict", status_code=409)
        if request.json.get("crash"):
            raise RuntimeError("unhandled")
        return json({"id": author.id, "name": author.name})

    @app.delete("/authors/<author_id:int>")
    async def remove(request, author_id: int):
        request.ctx.uow.register_deleted(await get_or_404(SnAuthor, author_id))
        return text("", status=204)

    client = SanicASGITestClient(app)
    _, response = await client.patch("/authors/1", json={"name": "Ada L."})
    assert response.status == 200 and response.json == {"id": 1, "name": "Ada L."}
    assert seen["same_uow"] is True
    assert await stored(engine) == ["Ada L.", "Bob"]

    for body, status in (({"name": "x", "conflict": True}, 409), ({"name": "y", "crash": True}, 500),
                         ({"name": None}, 500)):  # None: NOT NULL fails at commit
        _, response = await client.patch("/authors/1", json=body)
        assert response.status == status, body
    _, response = await client.patch("/authors/9", json={"name": "z"})
    assert response.status == 404
    assert await stored(engine) == ["Ada L.", "Bob"]

    _, response = await client.delete("/authors/2")
    assert response.status == 204
    assert await stored(engine) == ["Ada L."]


@pytest.mark.asyncio
async def test_failed_commit_uses_the_apps_error_handling(engine):
    import sqlite3

    app = new_app(manage_engine=False)

    @app.post("/authors/<author_id:int>/clear")
    async def clear(request, author_id: int):
        (await get_or_404(SnAuthor, author_id)).name = None  # NOT NULL: the commit fails
        return json({"ok": True})

    client = SanicASGITestClient(app)
    _, response = await client.post("/authors/1/clear")
    assert response.status == 500  # not the handler's 200

    @app.exception(sqlite3.IntegrityError)
    async def conflict(request, exception):
        return json({"error": "conflict"}, status=409)

    _, response = await client.post("/authors/2/clear")
    assert response.status == 409 and response.json == {"error": "conflict"}
    assert await stored(engine) == ["Ada", "Bob"]


@pytest.mark.asyncio
async def test_changes_from_response_middleware_and_streaming_are_committed(engine):
    app = new_app(manage_engine=False)

    @app.on_response
    async def count_visit(request, response):
        # Runs before LunarPhase's response middleware, so it is part of the commit.
        author = request.ctx.__dict__.get("author")
        if author is not None:
            author.visits += 1

    @app.get("/authors/<author_id:int>")
    async def show(request, author_id: int):
        request.ctx.author = await get_or_404(SnAuthor, author_id)
        return json({"name": request.ctx.author.name})

    @app.get("/authors/<author_id:int>/stream")
    async def stream(request, author_id: int):
        author = await get_or_404(SnAuthor, author_id)
        response = await request.respond(content_type="text/plain")
        await response.send("started ")
        author.visits = 10  # after the response started: committed when the handler is done
        await response.send("done")
        await response.eof()

    client = SanicASGITestClient(app)
    for _ in range(2):
        assert (await client.get("/authors/1"))[1].status == 200
    assert await stored(engine, "visits") == [2, 0]

    _, response = await client.get("/authors/2/stream")
    assert response.status == 200 and response.text == "started done"
    assert await stored(engine, "visits") == [2, 10]


@pytest.mark.asyncio
async def test_engine_connects_and_disconnects_with_the_server():
    events = []

    class FakeEngine:
        async def connect(self):
            events.append("engine connect")

        async def disconnect(self):
            events.append("engine disconnect")

    app = new_app(engine=FakeEngine())

    @app.get("/")
    async def index(request):
        events.append("request")
        return text("ok")

    _, response = await SanicASGITestClient(app).get("/")
    assert response.status == 200
    assert events == ["engine connect", "request", "engine disconnect"]
