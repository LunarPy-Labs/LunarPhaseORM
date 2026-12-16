# Web frameworks

This guide connects LunarPhaseORM to FastAPI, Litestar, Sanic, Starlette and any other ASGI framework, and explains exactly when each request's changes are saved.

!!! tip "New to LunarPhaseORM?"

    [Chapter 8](tutorial/08-web-api.md) of the tutorial builds a FastAPI application step by step, and [chapter 9](tutorial/09-testing.md) tests it.

---

LunarPhaseORM gives every HTTP request its own `UnitOfWork`. Within a request:

- queries share one identity map, so each row is one object;
- instances loaded in the request are tracked, and changes to them are saved without calling `save()`;
- all tracked changes are written in **one transaction, before the response is sent**. If that commit fails, the client receives a 500 error instead of a success response for data that was never saved.

| Integration | Status |
|---|---|
| FastAPI | `setup(app)`: `pip install "lunarphase-orm[fastapi]"` |
| Starlette and any ASGI framework | `UnitOfWorkMiddleware` (no extra dependency) |
| Litestar | `LunarPhasePlugin`: `pip install "lunarphase-orm[litestar]"` |
| Sanic | `setup(app)`: `pip install "lunarphase-orm[sanic]"` |

See [Models and fields](models-and-fields.md#pydantic-schemas-to_pydantic) for request and response schemas generated with `Model.to_pydantic()`.

### Supported versions

These are the oldest versions the test suite runs against (on Python 3.9). The extras install newer ones by default.

| Package | Minimum | Notes |
|---|---|---|
| Pydantic | 2.0 | for `Model.to_pydantic()` |
| FastAPI | 0.100 | with Starlette 0.27 |
| Starlette / plain ASGI | 0.27 | `UnitOfWorkMiddleware` itself has no dependency |
| Litestar | 2.19 | earlier 2.x releases fail to import with current `anyio`; with Pydantic installed, Litestar needs Pydantic 2.5+ |
| Sanic | 24.6 | earlier releases do not finish streamed responses in ASGI mode |

---

## FastAPI

```python
from typing import List

from fastapi import FastAPI

from lunarphase import BooleanField, Model, StringField, create_engine
from lunarphase.integrations.fastapi import UnitOfWorkDep, get_or_404, setup


class Author(Model):
    name = StringField(nullable=False)
    email = StringField()
    active = BooleanField(nullable=False, default=True)


AuthorOut = Author.to_pydantic()            # responses
AuthorIn = Author.to_pydantic("create")     # POST bodies (no id)
AuthorPatch = Author.to_pydantic("update")  # PATCH bodies (every field optional)

engine = create_engine("postgresql://app:secret@localhost/app")
app = FastAPI()
setup(app, engine)   # one UnitOfWork per request; connects the engine at startup


@app.get("/authors", response_model=List[AuthorOut])
async def list_authors(limit: int = 20):
    return await Author.query().order_by("id").limit(limit).all()


@app.post("/authors", response_model=AuthorOut, status_code=201)
async def create_author(body: AuthorIn):
    return await Author.create(**body.model_dump())   # inserted now, so the response has the id


@app.patch("/authors/{author_id}", response_model=AuthorOut)
async def update_author(author_id: int, body: AuthorPatch):
    author = await get_or_404(Author, author_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(author, key, value)
    return author   # no save(): committed before the response is sent


@app.delete("/authors/{author_id}", status_code=204)
async def delete_author(author_id: int, uow: UnitOfWorkDep):
    uow.register_deleted(await get_or_404(Author, author_id))
```

The full, runnable version is [`examples/fastapi_app.py`](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/examples/fastapi_app.py) (`uvicorn examples.fastapi_app:app`).

- `setup(app, engine=None, *, commit_on=..., manage_engine=True)` adds `UnitOfWorkMiddleware` and wraps the application's lifespan. The engine is connected before your own lifespan starts, so startup code can already query, and it is disconnected after your lifespan ends. Pass `manage_engine=False` to connect it yourself. Call `setup()` before the application starts.
- `UnitOfWorkDep` (or `Depends(get_unit_of_work)`) is the request's `UnitOfWork`, for `register_new()` / `register_deleted()`.
- `get_or_404(Model, pk)` returns the row or raises `HTTPException(404)` (`"Author not found"`).
- `response_model=Author.to_pydantic()` validates model instances directly; the default schema names are `Author`, `AuthorCreate` and `AuthorUpdate` in the OpenAPI document.
- The response body is built before the commit, from the values about to be committed. If the commit fails, the client gets a 500 instead.

---

## Litestar

```python
from typing import List

from litestar import Litestar, delete, get, patch

from lunarphase.core.uow import UnitOfWork
from lunarphase.integrations.litestar import LunarPhasePlugin, get_or_404

AuthorOut = Author.to_pydantic()
AuthorPatch = Author.to_pydantic("update")


@get("/authors")
async def list_authors() -> List[AuthorOut]:
    return await Author.query().order_by("id").all()   # model instances serialize directly


@patch("/authors/{author_id:int}")
async def update_author(author_id: int, data: AuthorPatch) -> AuthorOut:
    author = await get_or_404(Author, author_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(author, key, value)
    return author   # no save(): committed before the response is sent


@delete("/authors/{author_id:int}")
async def delete_author(author_id: int, uow: UnitOfWork) -> None:
    uow.register_deleted(await get_or_404(Author, author_id))


app = Litestar([list_authors, update_author, delete_author], plugins=[LunarPhasePlugin(engine)])
```

`LunarPhasePlugin(engine=None, *, commit_on=..., manage_engine=True, dependency_key="uow")`:

- adds `UnitOfWorkMiddleware` as the outermost middleware;
- provides the request's unit of work as the `uow` dependency (`dependency_key=` renames it, `None` leaves it out);
- lets handlers return model instances and lists of them; they are serialized as their field values. Annotate the handler with a `to_pydantic()` schema (`-> AuthorOut`) to document the response in OpenAPI;
- connects the engine before the app's lifespan managers and `on_startup` hooks, and disconnects it after the `on_shutdown` hooks (`manage_engine=False` to manage it yourself).

`get_or_404(Model, pk)` raises Litestar's `NotFoundException`. Recent Litestar releases prefer explicit parameter markers (`FromPath`, `JSONBody`, ...) and warn about the inferred style used above; both work with the plugin.

---

## Sanic

```python
from sanic import Sanic, empty, json

from lunarphase.integrations.sanic import get_or_404, setup

app = Sanic("authors")
setup(app, engine)   # one UnitOfWork per request; connects the engine in every worker

AuthorOut = Author.to_pydantic()


@app.patch("/authors/<author_id:int>")
async def update_author(request, author_id: int):
    author = await get_or_404(Author, author_id)
    author.name = request.json["name"]   # no save(): committed before the response is sent
    return json(AuthorOut.model_validate(author).model_dump(mode="json"))


@app.delete("/authors/<author_id:int>")
async def delete_author(request, author_id: int):
    request.ctx.uow.register_deleted(await get_or_404(Author, author_id))
    return empty()   # 204
```

`setup(app, engine=None, *, commit_on=..., manage_engine=True)`:

- starts the unit of work in request middleware that runs before yours, and commits it in response middleware that runs after yours, before anything is sent;
- if the commit fails, the response is replaced by the app's error response for that exception: a logged 500, or whatever an exception handler registered for it returns (e.g. `@app.exception(IntegrityError)` answering 409). Sanic itself would only log an error raised in response middleware and send the original response;
- the request's unit of work is `request.ctx.uow` (or `current_unit_of_work()`);
- connects the engine before the server starts and disconnects it after it stops, in every worker process. WebSocket requests get no unit of work.

`get_or_404(Model, pk)` raises Sanic's `NotFound`.

---

## Starlette (and other ASGI frameworks)

```python
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.routing import Route

from lunarphase import create_engine
from lunarphase.integrations.asgi import UnitOfWorkMiddleware, engine_lifespan

engine = create_engine("postgresql://app:secret@localhost/app")


async def rename_author(request):
    author = await Author.where(id=request.path_params["id"]).first()
    if author is None:
        raise HTTPException(404)
    author.name = (await request.json())["name"]   # no save(): committed before the response
    return JSONResponse({"id": author.id, "name": author.name})


app = Starlette(
    routes=[Route("/authors/{id:int}", rename_author, methods=["PATCH"])],
    middleware=[Middleware(UnitOfWorkMiddleware)],
    lifespan=engine_lifespan(engine),   # connect at startup, disconnect at shutdown
)
```

`UnitOfWorkMiddleware` is plain ASGI, so it also wraps any other ASGI application: `app = UnitOfWorkMiddleware(app)`.

---

## When changes are committed

| The request... | Result |
|---|---|
| returns a response with status < 400 | tracked changes are committed before the response is sent |
| returns a 4xx / 5xx response (including `HTTPException`) | tracked changes are discarded, also in memory |
| raises an exception | tracked changes are discarded |
| fails to commit (e.g. a constraint violation) | nothing is written; the client gets a 500 instead of the handler's response, and the error is re-raised so the server logs it (Sanic: see above) |

- **Tracked**: attribute changes on instances loaded during the request, plus objects passed to `current_unit_of_work().register_new()` / `.register_deleted()`.
- **Immediate**: `save()`, `create()`, `delete()` and `query.update()` / `.delete()` write at once, as outside a request, and are not undone by an error response. Wrap several of them in `async with engine.transaction():` when they must succeed or fail together.
- **After the response started**: changes made while streaming a body or in Starlette background tasks are committed when the application finishes.
- **Commit policy**: `Middleware(UnitOfWorkMiddleware, commit_on=lambda status: status < 500)` also commits for 4xx responses.
- **Engine**: the middleware uses the engine from `create_engine()`; pass `engine=` to use another one.
- **WebSockets and lifespan events** pass through without a unit of work. In a WebSocket handler, use `async with UnitOfWork().begin():` around each unit of work.
- `current_unit_of_work()` (from `lunarphase.core.uow`) returns the request's unit of work. Concurrent requests never share one.

## Cost

- A request that changes nothing opens no transaction.
- The middleware adds about 12 µs per request.
- Each instance loaded in a request is checked for changes when the response starts and again when the request ends, about 0.5 µs per instance each time. On SQLite, an endpoint that loads 20,000 rows took 76 ms instead of 51 ms (before serializing the rows).
