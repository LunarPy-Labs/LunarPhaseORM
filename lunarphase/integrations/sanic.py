"""Sanic integration: ``pip install "lunarphase-orm[sanic]"``.

::

    from sanic import Sanic, json
    from lunarphase.integrations.sanic import get_or_404, setup

    app = Sanic("app")
    setup(app)   # one UnitOfWork per request; engine connected at server start

    @app.patch("/authors/<author_id:int>")
    async def rename(request, author_id: int):
        author = await get_or_404(Author, author_id)
        author.name = request.json["name"]
        return json({"id": author.id, "name": author.name})   # saved before the response is sent

The request's unit of work is ``request.ctx.uow`` (or ``current_unit_of_work()``).
Commit rules are the same as for ``lunarphase.integrations.asgi``.
"""
import contextvars
from inspect import isawaitable
from typing import Any, Callable, Optional, Type, TypeVar

try:
    from sanic.exceptions import NotFound
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError(
        "lunarphase.integrations.sanic needs Sanic. Install it with 'pip install \"lunarphase-orm[sanic]\"'."
    ) from exc

from lunarphase.core.uow import UnitOfWork, _current_uow
from lunarphase.db.engine import DatabaseEngine, get_engine
from lunarphase.integrations._common import find_by_pk, not_found_detail
from lunarphase.integrations.asgi import commit_on_success

M = TypeVar("M")

__all__ = ["get_or_404", "setup"]

_STATE = "_lunarphase_uow_state"
# Request middleware with this priority runs first; response middleware runs last.
_PRIORITY = 1000


class _RequestState:
    __slots__ = ("uow", "token", "committing")

    def __init__(self, uow: UnitOfWork, token: "contextvars.Token[Optional[UnitOfWork]]"):
        self.uow = uow
        self.token = token
        self.committing: Optional[bool] = None  # decided when the response is about to be sent


def setup(
    app: Any,
    engine: Optional[DatabaseEngine] = None,
    *,
    commit_on: Callable[[int], bool] = commit_on_success,
    manage_engine: bool = True,
) -> Any:
    """Give every HTTP request of the Sanic ``app`` its own ``UnitOfWork``.

    * request middleware (runs first) starts the unit of work;
    * response middleware (runs last, before anything is sent) commits it,
      or rolls it back for 4xx / 5xx statuses. If the commit fails, the
      response is replaced by the app's error response for that exception
      (a logged 500 unless an exception handler for it is registered);
    * changes made after that, e.g. by a streaming handler, are committed
      when the handler has finished.

    Unless ``manage_engine=False``, the engine (default: the one from
    ``create_engine()``) is connected before the server starts and
    disconnected after it stops, in every worker. WebSocket requests get
    no unit of work. Returns ``app``.
    """

    async def begin(request: Any) -> None:
        if request.headers.get("upgrade", "").lower() == "websocket":
            return
        uow = UnitOfWork(engine)
        # Always a fresh one: keep-alive requests on a connection share a task.
        setattr(request.ctx, _STATE, _RequestState(uow, _current_uow.set(uow)))
        request.ctx.uow = uow

    async def decide(request: Any, response: Any) -> Any:
        state = getattr(request.ctx, _STATE, None)
        if state is None or state.committing is not None:
            return None  # no unit of work, or already decided
        state.committing = bool(commit_on(response.status))
        if not state.committing:
            await state.uow.rollback()
            return None
        try:
            await state.uow.commit()
        except Exception as exc:
            state.committing = False
            await state.uow.rollback()
            # Sanic only logs exceptions raised by response middleware and
            # sends the original response; a returned response replaces it.
            error_response = request.app.error_handler.response(request, exc)
            if isawaitable(error_response):
                error_response = await error_response
            return error_response
        return None

    async def finish(request: Any, response: Any) -> None:
        state = getattr(request.ctx, _STATE, None)
        if state is None:
            return
        delattr(request.ctx, _STATE)
        try:
            if state.committing:
                await state.uow.commit()  # changes made after the response middleware ran
            else:
                await state.uow.rollback()
        finally:
            try:
                _current_uow.reset(state.token)
            except ValueError:  # pragma: no cover - set in another context
                _current_uow.set(None)

    app.on_request(begin, priority=_PRIORITY)
    app.on_response(decide, priority=_PRIORITY)
    app.signal("http.lifecycle.response")(finish)

    if manage_engine:
        def target() -> DatabaseEngine:
            return engine or get_engine()

        async def connect(_app: Any) -> None:
            await target().connect()

        async def disconnect(_app: Any) -> None:
            await target().disconnect()

        app.before_server_start(connect)
        app.after_server_stop(disconnect)
    return app


async def get_or_404(model: Type[M], pk: Any, *, detail: Optional[str] = None) -> M:
    """The ``model`` row with primary key ``pk``, or ``NotFound`` (404)."""
    instance = await find_by_pk(model, pk)
    if instance is None:
        raise NotFound(not_found_detail(model, detail))
    return instance
