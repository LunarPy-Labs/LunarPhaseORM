"""FastAPI integration: ``pip install "lunarphase-orm[fastapi]"``.

::

    from fastapi import FastAPI
    from lunarphase.integrations.fastapi import UnitOfWorkDep, get_or_404, setup

    app = FastAPI()
    setup(app)   # one UnitOfWork per request; engine connected at startup

    @app.patch("/authors/{author_id}", response_model=Author.to_pydantic())
    async def rename(author_id: int, body: Author.to_pydantic("update")):
        author = await get_or_404(Author, author_id)
        for key, value in body.model_dump(exclude_unset=True).items():
            setattr(author, key, value)
        return author   # saved before the response is sent

See ``lunarphase.integrations.asgi`` for when changes are committed.
"""
from contextlib import asynccontextmanager
from typing import Annotated, Any, AsyncIterator, Callable, Optional, Type, TypeVar

try:
    from fastapi import Depends, HTTPException
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError(
        "lunarphase.integrations.fastapi needs FastAPI. Install it with 'pip install \"lunarphase-orm[fastapi]\"'."
    ) from exc

from lunarphase.core.uow import UnitOfWork, current_unit_of_work
from lunarphase.db.engine import DatabaseEngine
from lunarphase.integrations.asgi import UnitOfWorkMiddleware, commit_on_success, engine_lifespan

M = TypeVar("M")

__all__ = ["UnitOfWorkDep", "get_or_404", "get_unit_of_work", "setup"]


def setup(
    app: Any,
    engine: Optional[DatabaseEngine] = None,
    *,
    commit_on: Callable[[int], bool] = commit_on_success,
    manage_engine: bool = True,
) -> Any:
    """Give every request of ``app`` its own ``UnitOfWork``.

    Adds ``UnitOfWorkMiddleware`` and, unless ``manage_engine=False``,
    connects the engine (default: the one from ``create_engine()``) before
    the application's own lifespan starts and disconnects it after that
    lifespan ends, so startup code can already query. Call it before the
    application starts; it returns ``app``. Works for Starlette apps too.
    """
    app.add_middleware(UnitOfWorkMiddleware, engine=engine, commit_on=commit_on)
    if manage_engine:
        app_lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def lifespan(lifespan_app: Any) -> AsyncIterator[Any]:
            async with engine_lifespan(engine)(lifespan_app):
                async with app_lifespan(lifespan_app) as state:
                    yield state

        app.router.lifespan_context = lifespan
    return app


async def get_unit_of_work() -> UnitOfWork:
    """FastAPI dependency: the request's ``UnitOfWork``.

    Async on purpose: FastAPI runs plain ``def`` dependencies in a thread
    pool, outside the request's context.
    """
    uow = current_unit_of_work()
    if uow is None:
        raise RuntimeError(
            "No unit of work for this request: call lunarphase.integrations.fastapi.setup(app) "
            "or add UnitOfWorkMiddleware."
        )
    return uow


#: ``async def handler(uow: UnitOfWorkDep)``: the request's unit of work.
UnitOfWorkDep = Annotated[UnitOfWork, Depends(get_unit_of_work)]


async def get_or_404(model: Type[M], pk: Any, *, detail: Optional[str] = None) -> M:
    """The ``model`` row with primary key ``pk``, or ``HTTPException(404)``."""
    instance = await model.where(**{model._primary_key_name: pk}).first()  # type: ignore[attr-defined]
    if instance is None:
        raise HTTPException(status_code=404, detail=detail or f"{model.__name__} not found")
    return instance
