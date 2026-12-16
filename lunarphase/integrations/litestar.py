"""Litestar integration: ``pip install "lunarphase-orm[litestar]"``.

::

    from litestar import Litestar, patch
    from lunarphase.core.uow import UnitOfWork
    from lunarphase.integrations.litestar import LunarPhasePlugin, get_or_404

    AuthorOut = Author.to_pydantic()

    @patch("/authors/{author_id:int}")
    async def rename(author_id: int, data: Author.to_pydantic("update")) -> AuthorOut:
        author = await get_or_404(Author, author_id)
        for key, value in data.model_dump(exclude_unset=True).items():
            setattr(author, key, value)
        return author   # saved before the response is sent

    app = Litestar([rename], plugins=[LunarPhasePlugin()])

See ``lunarphase.integrations.asgi`` for when changes are committed.
"""
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Callable, Optional, Type, TypeVar, cast

try:
    from litestar.config.app import AppConfig
    from litestar.di import Provide
    from litestar.exceptions import ImproperlyConfiguredException, NotFoundException
    from litestar.middleware import DefineMiddleware
    from litestar.plugins import InitPluginProtocol
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError(
        "lunarphase.integrations.litestar needs Litestar. Install it with 'pip install \"lunarphase-orm[litestar]\"'."
    ) from exc

from lunarphase.core.model import Model
from lunarphase.core.uow import UnitOfWork
from lunarphase.db.engine import DatabaseEngine, get_engine
from lunarphase.integrations._common import find_by_pk, model_to_dict, not_found_detail, require_unit_of_work
from lunarphase.integrations.asgi import UnitOfWorkMiddleware, commit_on_success

M = TypeVar("M")

__all__ = ["LunarPhasePlugin", "get_or_404", "get_unit_of_work"]


async def get_unit_of_work() -> UnitOfWork:
    """The request's ``UnitOfWork`` (the plugin provides it as the ``uow`` dependency)."""
    return require_unit_of_work("add LunarPhasePlugin() to the Litestar app's plugins")


async def get_or_404(model: Type[M], pk: Any, *, detail: Optional[str] = None) -> M:
    """The ``model`` row with primary key ``pk``, or ``NotFoundException`` (404)."""
    instance = await find_by_pk(model, pk)
    if instance is None:
        raise NotFoundException(detail=not_found_detail(model, detail))
    return instance


class LunarPhasePlugin(InitPluginProtocol):
    """Request-scoped ``UnitOfWork`` for a Litestar app.

    * adds ``UnitOfWorkMiddleware`` (outermost of the app's middleware);
    * provides the request's unit of work as the dependency ``dependency_key``
      (default ``"uow"``; ``None`` to skip);
    * lets handlers return model instances: they are serialized as their
      field values, so ``-> AuthorOut`` with ``AuthorOut = Author.to_pydantic()``
      documents the response;
    * unless ``manage_engine=False``, connects the engine (default: the one
      from ``create_engine()``) before the app's lifespan managers and
      ``on_startup`` hooks, and disconnects it after its ``on_shutdown`` hooks.
    """

    def __init__(
        self,
        engine: Optional[DatabaseEngine] = None,
        *,
        commit_on: Callable[[int], bool] = commit_on_success,
        manage_engine: bool = True,
        dependency_key: Optional[str] = "uow",
    ):
        self.engine = engine
        self.commit_on = commit_on
        self.manage_engine = manage_engine
        self.dependency_key = dependency_key

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        app_config.middleware.insert(
            0, DefineMiddleware(cast(Any, UnitOfWorkMiddleware), engine=self.engine, commit_on=self.commit_on)
        )
        if self.dependency_key is not None:
            if self.dependency_key in app_config.dependencies:
                raise ImproperlyConfiguredException(
                    f"LunarPhasePlugin: the app already has a dependency named {self.dependency_key!r}; "
                    "pass dependency_key= to use another name"
                )
            app_config.dependencies[self.dependency_key] = Provide(get_unit_of_work)
        app_config.type_encoders = {**(app_config.type_encoders or {}), Model: model_to_dict}
        if self.manage_engine:
            # Lifespan managers are entered first and on_shutdown hooks run
            # last, so the engine is up for all of the app's own hooks.
            app_config.lifespan.insert(0, self._connect)
            app_config.on_shutdown.append(self._disconnect)
        return app_config

    def _target(self) -> DatabaseEngine:
        return self.engine or get_engine()

    @asynccontextmanager
    async def _connect(self, app: Any) -> AsyncIterator[None]:
        await self._target().connect()
        yield

    async def _disconnect(self) -> None:
        await self._target().disconnect()
