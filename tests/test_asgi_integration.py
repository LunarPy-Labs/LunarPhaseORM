"""UnitOfWorkMiddleware: one UnitOfWork per HTTP request (plain ASGI and Starlette)."""
import asyncio

import pytest
import pytest_asyncio

from lunarphase import IntegerField, Model, StringField, create_engine
from lunarphase.core.uow import current_unit_of_work
from lunarphase.integrations.asgi import UnitOfWorkMiddleware, engine_lifespan
from lunarphase.migrations.diff import MigrationDiff


class AsAuthor(Model):
    __tablename__ = "as_authors"
    name = StringField(nullable=False)
    visits = IntegerField(default=0)


@pytest_asyncio.fixture
async def engine():
    engine = create_engine("sqlite:///:memory:")
    for sql in (await MigrationDiff.generate_diff([AsAuthor]))[0]:
        await engine.execute(sql)
    for name in ("Ada", "Bob"):
        await AsAuthor.create(name=name)
    yield engine
    await engine.disconnect()


@pytest.fixture
def transactions(engine, monkeypatch):
    """Counts transactions opened on the engine."""
    calls = []
    original = engine.transaction

    def counting():
        calls.append(1)
        return original()

    monkeypatch.setattr(engine, "transaction", counting)
    return calls


async def stored_name(engine, author_id=1):
    row = await engine.fetch_one("SELECT name FROM as_authors WHERE id = ?", (author_id,))
    return row["name"]


def endpoint(handler, status=200, after_start=None):
    """A plain ASGI app: runs ``handler()``, starts the response, runs ``after_start()``, sends the body."""
    async def app(scope, receive, send):
        await handler()
        await send({"type": "http.response.start", "status": status, "headers": []})
        if after_start is not None:
            await after_start()
        await send({"type": "http.response.body", "body": b"ok"})
    return app


async def request(app, scope_type="http", on_send=None):
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if on_send is not None:
            await on_send(message)
        messages.append(message)

    await app({"type": scope_type, "method": "GET", "path": "/", "headers": []}, receive, send)
    return messages


# --- plain ASGI ---------------------------------------------------------------

@pytest.mark.asyncio
async def test_tracked_changes_are_committed_before_the_response_is_sent(engine):
    async def handler():
        author = await AsAuthor.where(id=1).first()
        author.name = "Ada Lovelace"  # no save(): the unit of work tracks it

    seen_at_start = []

    async def on_send(message):
        if message["type"] == "http.response.start":
            seen_at_start.append(await stored_name(engine))

    messages = await request(UnitOfWorkMiddleware(endpoint(handler)), on_send=on_send)
    assert [m["type"] for m in messages] == ["http.response.start", "http.response.body"]
    assert seen_at_start == ["Ada Lovelace"]  # already in the database when the client hears "200"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 404, 422, 500])
async def test_error_responses_roll_back(engine, status):
    loaded = []

    async def handler():
        author = await AsAuthor.where(id=1).first()
        author.name = "changed"
        loaded.append(author)

    await request(UnitOfWorkMiddleware(endpoint(handler, status=status)))
    assert await stored_name(engine) == "Ada"
    assert loaded[0].name == "Ada" and not loaded[0].is_dirty  # in-memory change discarded


@pytest.mark.asyncio
async def test_exception_before_the_response_rolls_back(engine):
    async def handler():
        author = await AsAuthor.where(id=1).first()
        author.name = "changed"
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        await request(UnitOfWorkMiddleware(endpoint(handler)))
    assert await stored_name(engine) == "Ada"
    assert current_unit_of_work() is None  # context restored


@pytest.mark.asyncio
async def test_failed_commit_sends_nothing(engine):
    async def handler():
        (await AsAuthor.where(id=1).first()).visits = 5
        (await AsAuthor.where(id=2).first()).name = None  # NOT NULL: the commit fails

    sent = []

    async def on_send(message):
        sent.append(message)

    with pytest.raises(Exception, match="NOT NULL"):  # re-raised for the server's log
        await request(UnitOfWorkMiddleware(endpoint(handler)), on_send=on_send)
    assert [m["type"] for m in sent] == ["http.response.start", "http.response.body"]
    assert sent[0]["status"] == 500 and sent[1]["body"] == b"Internal Server Error"  # not the app's 200
    row = await engine.fetch_one("SELECT visits FROM as_authors WHERE id = 1")
    assert row["visits"] == 0  # the whole commit was rolled back


@pytest.mark.asyncio
async def test_registered_objects_and_identity_map(engine):
    async def handler():
        uow = current_unit_of_work()
        first, again = await AsAuthor.where(id=1).first(), await AsAuthor.where(name="Ada").first()
        assert first is again  # one object per row within a request
        uow.register_new(AsAuthor(name="Cy"))
        uow.register_deleted(await AsAuthor.where(id=2).first())

    await request(UnitOfWorkMiddleware(endpoint(handler)))
    assert sorted(a.name for a in await AsAuthor.all()) == ["Ada", "Cy"]


@pytest.mark.asyncio
async def test_read_only_requests_open_no_transaction(engine, transactions):
    async def handler():
        assert len(await AsAuthor.all()) == 2

    await request(UnitOfWorkMiddleware(endpoint(handler)))
    assert transactions == []


@pytest.mark.asyncio
async def test_changes_made_while_streaming_are_committed(engine):
    state = {}

    async def handler():
        state["author"] = await AsAuthor.where(id=1).first()

    async def after_start():
        state["author"].visits = 7

    await request(UnitOfWorkMiddleware(endpoint(handler, after_start=after_start)))
    assert (await engine.fetch_one("SELECT visits FROM as_authors WHERE id = 1"))["visits"] == 7


@pytest.mark.asyncio
async def test_custom_commit_policy(engine):
    async def handler():
        (await AsAuthor.where(id=1).first()).name = "kept"

    app = UnitOfWorkMiddleware(endpoint(handler, status=404), commit_on=lambda status: status < 500)
    await request(app)
    assert await stored_name(engine) == "kept"


@pytest.mark.asyncio
async def test_concurrent_requests_are_isolated(engine):
    gate = asyncio.Event()
    seen = {}

    def handler_for(author_id, name):
        async def handler():
            author = await AsAuthor.where(id=author_id).first()
            shared = await AsAuthor.where(id=1).first()
            seen[name] = (current_unit_of_work(), shared)
            author.name = name
            if len(seen) < 2:
                await gate.wait()  # both requests are in flight at once
            gate.set()
        return handler

    await asyncio.gather(
        request(UnitOfWorkMiddleware(endpoint(handler_for(1, "Ada 2")))),
        request(UnitOfWorkMiddleware(endpoint(handler_for(2, "Bob 2")))),
    )
    (uow_a, row_a), (uow_b, row_b) = seen["Ada 2"], seen["Bob 2"]
    assert uow_a is not uow_b and row_a is not row_b  # separate identity maps
    assert [await stored_name(engine, 1), await stored_name(engine, 2)] == ["Ada 2", "Bob 2"]


@pytest.mark.asyncio
async def test_nested_middleware_and_non_http_scopes(engine, transactions):
    seen = []

    async def handler():
        seen.append(current_unit_of_work())
        (await AsAuthor.where(id=1).first()).visits = 1

    await request(UnitOfWorkMiddleware(UnitOfWorkMiddleware(endpoint(handler))))
    assert seen[0] is not None and len(transactions) == 1  # the outer middleware owns the request

    async def websocket_app(scope, receive, send):
        seen.append(current_unit_of_work())

    await request(UnitOfWorkMiddleware(websocket_app), scope_type="websocket")
    assert seen[-1] is None


@pytest.mark.asyncio
async def test_engine_lifespan_connects_and_disconnects():
    events = []

    class FakeEngine:
        async def connect(self):
            events.append("connect")

        async def disconnect(self):
            events.append("disconnect")

    async with engine_lifespan(FakeEngine())(app=None):
        events.append("serving")
    assert events == ["connect", "serving", "disconnect"]


# --- Starlette ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_starlette_application(engine):
    httpx = pytest.importorskip("httpx")
    pytest.importorskip("starlette")
    from starlette.applications import Starlette
    from starlette.exceptions import HTTPException
    from starlette.middleware import Middleware
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def rename(request):
        author = await AsAuthor.where(id=int(request.path_params["id"])).first()
        if author is None:
            raise HTTPException(404)
        data = await request.json()
        author.name = data["name"]
        if data.get("conflict"):
            raise HTTPException(409)  # after the change: rolled back
        if data.get("crash"):
            raise RuntimeError("unhandled")
        return JSONResponse({"id": author.id, "name": author.name})

    app = Starlette(routes=[Route("/authors/{id:int}", rename, methods=["PATCH"])],
                    middleware=[Middleware(UnitOfWorkMiddleware)])
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.patch("/authors/1", json={"name": "Ada L."})
        assert response.status_code == 200 and response.json() == {"id": 1, "name": "Ada L."}
        assert await stored_name(engine) == "Ada L."

        assert (await client.patch("/authors/1", json={"name": "x", "conflict": True})).status_code == 409
        assert (await client.patch("/authors/1", json={"name": "y", "crash": True})).status_code == 500
        assert (await client.patch("/authors/1", json={"name": None})).status_code == 500  # NOT NULL at commit
        assert (await client.patch("/authors/99", json={"name": "z"})).status_code == 404
    assert await stored_name(engine) == "Ada L."
