import asyncio
import weakref
from typing import Any, Awaitable, Callable, Dict, Hashable, List, Optional, Set


class DeferredAutoBatcher:
    """Coalesce concurrent ``load(key)`` calls into one batch fetch.

    Every key requested before the event loop gets back to the scheduled flush
    (e.g. all coroutines started by one ``asyncio.gather``) is resolved by a
    single ``batch_fetch_fn(keys)`` call. Results are not cached: once a batch
    completes, the next ``load`` triggers a fresh fetch.

    Sequential ``await``s cannot be batched this way: each one finishes before
    the next key is requested. Use eager loading for those loops.

    ``scope_fn`` returns a hashable key; callers only share a batch with callers
    in the same scope (relations use it to keep transactions apart).
    """

    def __init__(
        self,
        batch_fetch_fn: Callable[[List[Any]], Awaitable[Dict[Any, Any]]],
        default_factory: Callable[[], Any] = list,
        scope_fn: Optional[Callable[[], Hashable]] = None,
    ):
        self.batch_fetch_fn = batch_fetch_fn
        self.default_factory = default_factory
        self.scope_fn = scope_fn
        # loop -> scope -> {key: future}; a weak map so closed loops are dropped.
        self._pending: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[Hashable, Dict[Any, asyncio.Future]]]" = weakref.WeakKeyDictionary()
        self._tasks: Set["asyncio.Task[Any]"] = set()

    async def load(self, key: Any) -> Any:
        loop = asyncio.get_running_loop()
        scope = self.scope_fn() if self.scope_fn is not None else None
        scopes = self._pending.setdefault(loop, {})
        batch = scopes.get(scope)
        if batch is None:
            batch = scopes[scope] = {}
            # Runs after every callback already queued, i.e. after the other
            # tasks of the current gather() have registered their keys.
            loop.call_soon(self._flush, loop, scope)
        fut = batch.get(key)
        if fut is None:
            fut = batch[key] = loop.create_future()
        return await fut

    def _flush(self, loop: asyncio.AbstractEventLoop, scope: Hashable) -> None:
        batch = self._pending.get(loop, {}).pop(scope, None)
        if not batch:
            return
        task = loop.create_task(self._execute_batch(batch))
        # Keep a reference so the task is not garbage-collected mid-flight.
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _execute_batch(self, batch: Dict[Any, asyncio.Future]) -> None:
        keys = list(batch)
        try:
            results: Dict[Any, Any] = await self.batch_fetch_fn(keys)
        except BaseException as exc:
            for fut in batch.values():
                if fut.done():
                    continue
                if isinstance(exc, asyncio.CancelledError):
                    fut.cancel()
                else:
                    fut.set_exception(exc)
            if not isinstance(exc, Exception):
                raise
            return
        for key, fut in batch.items():
            if not fut.done():
                fut.set_result(results[key] if key in results else self.default_factory())
