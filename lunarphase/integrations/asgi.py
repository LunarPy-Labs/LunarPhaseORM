"""Request-scoped Unit of Work for ASGI applications (Starlette, FastAPI, ...).

``UnitOfWorkMiddleware`` gives every HTTP request its own ``UnitOfWork``:

* queries in the request share one identity map (one object per row), and
  instances loaded in the request are tracked;
* when the application starts its response, tracked changes and
  ``uow.register_new()`` / ``uow.register_deleted()`` objects are written in
  one transaction, or discarded for 4xx / 5xx responses;
* the commit happens *before* the response is sent. If it fails, the
  application's response is replaced by a plain 500 response and the error
  is re-raised (so the server logs it), instead of the client receiving a
  success response for data that was never saved.

``save()``, ``create()`` and ``delete()`` keep writing immediately, as
outside a request. Use ``async with engine.transaction():`` in a handler
when several such writes must succeed or fail together.

No dependency is needed: this is plain ASGI.
"""
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, MutableMapping, Optional

from lunarphase.core.uow import UnitOfWork, _current_uow, current_unit_of_work
from lunarphase.db.engine import DatabaseEngine, get_engine

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def commit_on_success(status: int) -> bool:
    """The default commit policy: commit for status codes below 400."""
    return status < 400


class UnitOfWorkMiddleware:
    """One ``UnitOfWork`` per HTTP request; see the module documentation.

    ``engine`` defaults to the engine of ``create_engine()``. ``commit_on``
    decides from the response status code whether to commit (default:
    status < 400). Inside a request, ``current_unit_of_work()`` returns the
    request's unit of work.

    Changes made after the response started (e.g. while streaming the body)
    are committed when the application returns. WebSocket and lifespan
    events pass through without a unit of work.
    """

    def __init__(
        self,
        app: ASGIApp,
        engine: Optional[DatabaseEngine] = None,
        *,
        commit_on: Callable[[int], bool] = commit_on_success,
    ):
        self.app = app
        self.engine = engine
        self.commit_on = commit_on

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # An enclosing unit of work (e.g. this middleware on a parent app) owns the request.
        if scope["type"] != "http" or current_unit_of_work() is not None:
            await self.app(scope, receive, send)
            return

        uow = UnitOfWork(self.engine)
        committing: Optional[bool] = None  # decided when the response starts
        commit_error: Optional[BaseException] = None

        async def send_with_commit(message: Message) -> None:
            nonlocal committing, commit_error
            if commit_error is not None:
                return  # the application's response is replaced by a 500
            if message["type"] == "http.response.start" and committing is None:
                committing = bool(self.commit_on(message["status"]))
                if not committing:
                    await uow.rollback()
                else:
                    try:
                        await uow.commit()
                    except Exception as exc:
                        # Not raised here: frameworks treat errors from send()
                        # as "after the response started" and mishandle them.
                        commit_error = exc
                        await uow.rollback()
                        return
            await send(message)

        token = _current_uow.set(uow)
        try:
            await self.app(scope, receive, send_with_commit)
        except BaseException:
            await uow.rollback()
            raise
        else:
            if commit_error is not None:
                await _send_server_error(send)
                raise commit_error
            if committing:
                await uow.commit()  # changes made while streaming the body
            else:
                await uow.rollback()  # error status, or no response at all
        finally:
            _current_uow.reset(token)


async def _send_server_error(send: Send) -> None:
    body = b"Internal Server Error"
    await send({
        "type": "http.response.start",
        "status": 500,
        "headers": [(b"content-type", b"text/plain; charset=utf-8"), (b"content-length", str(len(body)).encode())],
    })
    await send({"type": "http.response.body", "body": body})


def engine_lifespan(engine: Optional[DatabaseEngine] = None) -> Callable[[Any], Any]:
    """A ``lifespan=`` handler for Starlette / FastAPI.

    Connects the engine (default: the one from ``create_engine()``) at
    startup, so a wrong URL fails before the first request, and disconnects
    it at shutdown::

        app = Starlette(routes=..., lifespan=engine_lifespan(engine))
    """

    @asynccontextmanager
    async def lifespan(app: Any) -> AsyncIterator[None]:
        target = engine or get_engine()
        await target.connect()
        try:
            yield
        finally:
            await target.disconnect()

    return lifespan
