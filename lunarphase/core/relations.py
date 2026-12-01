from __future__ import annotations

import asyncio
import weakref
from typing import Any, Awaitable, Dict, Hashable, Iterable, List, Optional, Tuple, Type

from lunarphase.core.uow import current_unit_of_work
from lunarphase.db.engine import _peek_engine
from lunarphase.query.batcher import DeferredAutoBatcher


async def _resolved(value: Any) -> Any:
    return value


def _batch_scope() -> Hashable:
    """Callers share a batch only within the same transaction and session."""
    engine = _peek_engine()
    tx = engine.transaction_token() if engine is not None else None
    return (tx, current_unit_of_work())


class _SiblingGroup:
    """Instances returned by the same query ("siblings").

    Accessing a relation on one sibling loads it for every sibling with a
    single query. Instances are held weakly, so keeping one object alive does
    not keep the whole result set in memory.
    """

    __slots__ = ("_refs", "_inflight")

    def __init__(self, instances: Iterable[Any] = ()):
        self._refs = list(map(weakref.ref, instances))
        self._inflight: Dict[str, "asyncio.Future[Any]"] = {}

    def members(self) -> List[Any]:
        return [inst for inst in (ref() for ref in self._refs) if inst is not None]


def attach_siblings(instances: List[Any], dedupe: bool = False) -> None:
    """Group instances loaded together (no-op for fewer than two).

    ``dedupe`` is needed only when an identity map can return the same
    instance for several rows.
    """
    if dedupe:
        instances = list(dict.fromkeys(instances))
    if len(instances) < 2:
        return
    group = _SiblingGroup(instances)
    for inst in instances:
        inst.__dict__["_sibling_group"] = group


class RelationDescriptor:
    """Base for relation descriptors.

    Accessing a relation returns an awaitable. How it is loaded:

    * already cached (``with_relations()`` or an earlier sibling load): no query;
    * the instance came from a query with other rows: the relation is loaded
      for all of those rows at once and cached on each ("sibling loading"),
      so ``for a in authors: await a.posts`` runs one query, not N;
    * otherwise: concurrent accesses (``asyncio.gather``) are coalesced into a
      single ``IN (...)`` query and nothing is cached.
    """

    def __init__(self, target_model_getter: Any, foreign_key: Optional[str] = None):
        self._target_model_raw = target_model_getter
        self.foreign_key = foreign_key
        self.name = ""
        self.owner_class = None
        self._batchers: Dict[str, DeferredAutoBatcher] = {}

    def __set_name__(self, owner, name: str):
        self.name = name
        self.owner_class = owner

    @property
    def target_model(self) -> Type[Any]:
        if callable(self._target_model_raw) and not isinstance(self._target_model_raw, type):
            return self._target_model_raw()
        return self._target_model_raw

    # Eager-load cache, keyed by the value the relation was loaded for, so a
    # changed foreign key never returns a stale related object.
    def _cache_get(self, instance: Any, key: Any) -> Tuple[bool, Any]:
        cache = instance.__dict__.get("_relation_cache")
        if cache and self.name in cache:
            cached_key, value = cache[self.name]
            if cached_key == key:
                return True, value
        return False, None

    def _cache_set(self, instance: Any, key: Any, value: Any) -> None:
        instance.__dict__.setdefault("_relation_cache", {})[self.name] = (key, value)

    def _lazy(self, instance: Any, key: Any, lookup_column: str) -> Awaitable[Any]:
        group = instance.__dict__.get("_sibling_group")
        if group is not None:
            return self._load_via_siblings(instance, key, lookup_column, group)
        return self._batcher(lookup_column).load(key)

    async def _load_via_siblings(self, instance: Any, key: Any, lookup_column: str, group: _SiblingGroup) -> Any:
        task = group._inflight.get(self.name)
        if task is None:
            # One load per relation per group, shared by concurrent accessors.
            task = asyncio.ensure_future(self.eager_load(group.members()))
            group._inflight[self.name] = task

            def _forget(done: "asyncio.Future[Any]", name: str = self.name) -> None:
                if group._inflight.get(name) is done:
                    del group._inflight[name]

            task.add_done_callback(_forget)
        # shield: a cancelled accessor must not cancel the load other siblings await.
        await asyncio.shield(task)
        hit, value = self._cache_get(instance, key)
        if hit:
            return value
        # The key changed while loading; fall back to a direct load.
        return await self._batcher(lookup_column).load(key)

    def _batcher(self, lookup_column: str) -> DeferredAutoBatcher:
        batcher = self._batchers.get(lookup_column)
        if batcher is None:
            async def fetch(keys: List[Any]) -> Dict[Any, Any]:
                return await self._fetch(lookup_column, keys)

            batcher = DeferredAutoBatcher(fetch, default_factory=self._empty, scope_fn=_batch_scope)
            self._batchers[lookup_column] = batcher
        return batcher

    async def _fetch_grouped(self, lookup_column: str, keys: List[Any]) -> Dict[Any, List[Any]]:
        records = await self.target_model.where(**{f"{lookup_column}__in": keys}).all()
        grouped: Dict[Any, List[Any]] = {k: [] for k in keys}
        for rec in records:
            value = getattr(rec, lookup_column, None)
            if value in grouped:
                grouped[value].append(rec)
        return grouped

    # Subclass hooks
    def _empty(self) -> Any:
        return None

    async def _fetch(self, lookup_column: str, keys: List[Any]) -> Dict[Any, Any]:
        raise NotImplementedError

    async def _eager_load_by(self, instances: List[Any], key_of, lookup_column: str) -> None:
        keys = list(dict.fromkeys(k for k in (key_of(inst) for inst in instances) if k is not None))
        results = await self._fetch(lookup_column, keys) if keys else {}
        for inst in instances:
            key = key_of(inst)
            if key is not None:
                self._cache_set(inst, key, results.get(key, self._empty()))


class HasMany(RelationDescriptor):
    def _fk(self, owner: Type[Any]) -> str:
        return self.foreign_key or f"{owner.__name__.lower()}_id"

    def _empty(self) -> Any:
        return []

    async def _fetch(self, lookup_column: str, keys: List[Any]) -> Dict[Any, Any]:
        return await self._fetch_grouped(lookup_column, keys)

    def __get__(self, instance, owner):
        if instance is None:
            return self
        owner_pk = getattr(instance, owner._primary_key_name, None)
        if owner_pk is None:
            return _resolved([])
        hit, value = self._cache_get(instance, owner_pk)
        if hit:
            return _resolved(value)
        return self._lazy(instance, owner_pk, self._fk(owner))

    async def eager_load(self, instances: List[Any]):
        if not instances:
            return
        owner = type(instances[0])
        pk_name = owner._primary_key_name
        await self._eager_load_by(instances, lambda inst: getattr(inst, pk_name, None), self._fk(owner))


class HasOne(RelationDescriptor):
    def _fk(self, owner: Type[Any]) -> str:
        return self.foreign_key or f"{owner.__name__.lower()}_id"

    async def _fetch(self, lookup_column: str, keys: List[Any]) -> Dict[Any, Any]:
        grouped = await self._fetch_grouped(lookup_column, keys)
        return {k: (recs[0] if recs else None) for k, recs in grouped.items()}

    def __get__(self, instance, owner):
        if instance is None:
            return self
        owner_pk = getattr(instance, owner._primary_key_name, None)
        if owner_pk is None:
            return _resolved(None)
        hit, value = self._cache_get(instance, owner_pk)
        if hit:
            return _resolved(value)
        return self._lazy(instance, owner_pk, self._fk(owner))

    async def eager_load(self, instances: List[Any]):
        if not instances:
            return
        owner = type(instances[0])
        pk_name = owner._primary_key_name
        await self._eager_load_by(instances, lambda inst: getattr(inst, pk_name, None), self._fk(owner))


class BelongsTo(RelationDescriptor):
    def _fk(self) -> str:
        return self.foreign_key or f"{self.target_model.__name__.lower()}_id"

    async def _fetch(self, lookup_column: str, keys: List[Any]) -> Dict[Any, Any]:
        grouped = await self._fetch_grouped(lookup_column, keys)
        return {k: (recs[0] if recs else None) for k, recs in grouped.items()}

    def __get__(self, instance, owner):
        if instance is None:
            return self
        fk_val = getattr(instance, self._fk(), None)
        if fk_val is None:
            return _resolved(None)
        hit, value = self._cache_get(instance, fk_val)
        if hit:
            return _resolved(value)
        return self._lazy(instance, fk_val, self.target_model._primary_key_name)

    async def eager_load(self, instances: List[Any]):
        if not instances:
            return
        fk = self._fk()
        await self._eager_load_by(
            instances, lambda inst: getattr(inst, fk, None), self.target_model._primary_key_name
        )
