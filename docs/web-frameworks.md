# Web Frameworks

LunarPhaseORM can give every HTTP request its own `UnitOfWork`. Within a request:

- queries share one identity map, so each row is one object;
- instances loaded in the request are tracked, and changes to them are saved without calling `save()`;
- all tracked changes are written in **one transaction, before the response is sent**. If that commit fails, the client receives a 500 error instead of a success response for data that was never saved.

| Integration | Status |
|---|---|
| Starlette and any ASGI framework | `UnitOfWorkMiddleware` (no extra dependency) |
| FastAPI | planned: `pip install "lunarphase-orm[fastapi]"` |
| Litestar, Sanic | planned |

See [Models & Fields](models-and-fields.md#5-pydantic-schemas-modelto_pydantic) for request and response schemas generated with `Model.to_pydantic()`.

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
| fails to commit (e.g. a constraint violation) | nothing is written, the error propagates and the client gets a 500 |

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
