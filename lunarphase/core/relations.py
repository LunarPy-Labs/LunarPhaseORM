from __future__ import annotations

import asyncio
import re
import weakref
from typing import Any, Awaitable, Callable, Dict, Generator, Hashable, Iterable, List, Optional, Tuple, Type, Union

from lunarphase.core.ast import BinaryOp, ColumnRef, Literal
from lunarphase.core.fields import ForeignKeyField
from lunarphase.core.uow import current_unit_of_work
from lunarphase.db.engine import _peek_engine, get_engine
from lunarphase.query.batcher import DeferredAutoBatcher

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?$")
_PIVOT_KEY = "lunarphase_pivot_key"  # alias of the pivot's owner column in many-to-many queries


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


def _foreign_key_to(model: Type[Any], target: Type[Any], relation: str) -> Optional[str]:
    """The ``ForeignKeyField`` of ``model`` that references ``target``, if exactly one."""
    names = [
        name for name, field in getattr(model, "_fields", {}).items()
        if isinstance(field, ForeignKeyField) and field.target_model is target
    ]
    if len(names) > 1:
        raise ValueError(
            f"{relation}: {model.__name__} has several foreign keys to {target.__name__} "
            f"({', '.join(names)}); pass foreign_key= to choose one"
        )
    return names[0] if names else None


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
        self.owner_class: Optional[Type[Any]] = None
        self._batchers: Dict[str, DeferredAutoBatcher] = {}
        self._fk_by_owner: Dict[Any, str] = {}  # foreign key column, resolved on first use

    def _resolve_fk(self, owner: Type[Any], child: Type[Any], parent: Type[Any]) -> str:
        """``foreign_key``, else the ForeignKeyField of ``child`` pointing at
        ``parent``, else ``<parent>_id``."""
        fk = self._fk_by_owner.get(owner)
        if fk is None:
            relation = f"{owner.__name__}.{self.name}"
            fk = self.foreign_key or _foreign_key_to(child, parent, relation) or f"{parent.__name__.lower()}_id"
            self._fk_by_owner[owner] = fk
        return fk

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
    async def eager_load(self, instances: List[Any]) -> None:
        """Load this relation for ``instances`` with one query and cache it on each."""
        raise NotImplementedError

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

    def _loaded(self, instances: List[Any]) -> List[Any]:
        """The related objects cached on ``instances`` (after ``eager_load``), each once."""
        related: Dict[int, Any] = {}
        for inst in instances:
            cache = inst.__dict__.get("_relation_cache")
            if not cache or self.name not in cache:
                continue
            value = cache[self.name][1]
            for obj in value if isinstance(value, list) else (value,):
                if obj is not None:
                    related.setdefault(id(obj), obj)
        return list(related.values())


class HasMany(RelationDescriptor):
    def _fk(self, owner: Type[Any]) -> str:
        return self._resolve_fk(owner, self.target_model, owner)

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
        return self._resolve_fk(owner, self.target_model, owner)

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
    def _fk(self, owner: Optional[Type[Any]] = None) -> str:
        model = owner if owner is not None else self.owner_class
        if model is None:
            raise TypeError(f"BelongsTo {self.name!r} is not attached to a model class")
        return self._resolve_fk(model, model, self.target_model)

    async def _fetch(self, lookup_column: str, keys: List[Any]) -> Dict[Any, Any]:
        grouped = await self._fetch_grouped(lookup_column, keys)
        return {k: (recs[0] if recs else None) for k, recs in grouped.items()}

    def __get__(self, instance, owner):
        if instance is None:
            return self
        fk_val = getattr(instance, self._fk(owner), None)
        if fk_val is None:
            return _resolved(None)
        hit, value = self._cache_get(instance, fk_val)
        if hit:
            return _resolved(value)
        return self._lazy(instance, fk_val, self.target_model._primary_key_name)

    async def eager_load(self, instances: List[Any]):
        if not instances:
            return
        fk = self._fk(type(instances[0]))
        await self._eager_load_by(
            instances, lambda inst: getattr(inst, fk, None), self.target_model._primary_key_name
        )


class BelongsToMany(RelationDescriptor):
    """Many-to-many through a pivot table: ``Post.tags``, ``Tag.posts``.

    ``through`` is the pivot model (or its table name). Its columns default to
    the pivot's ``ForeignKeyField`` to each side, else ``<owner>_id`` and
    ``<target>_id``; pass ``foreign_key=`` (owner side) and ``related_key=``
    (target side) to name them, e.g. for a model related to itself.

    ``await post.tags`` loads the related rows; ``post.tags.attach()``,
    ``.detach()`` and ``.sync()`` change the pivot rows.
    """

    def __init__(
        self,
        target_model_getter: Any,
        through: Any,
        foreign_key: Optional[str] = None,
        related_key: Optional[str] = None,
    ):
        super().__init__(target_model_getter, foreign_key)
        self._through_raw = through
        self.related_key = related_key
        self._keys: Optional[Tuple[str, str]] = None

    @property
    def through(self) -> Any:
        """The pivot model, or the pivot table name."""
        through = self._through_raw
        if callable(through) and not isinstance(through, type):
            through = through()
        return through

    @property
    def pivot_table(self) -> str:
        through = self.through
        table = through if isinstance(through, str) else getattr(through, "__tablename__", None)
        if not isinstance(table, str) or not _IDENTIFIER.match(table):
            raise TypeError(f"{self._label()}: through= must be a model or a table name, got {through!r}")
        return table

    def _label(self) -> str:
        owner = self.owner_class.__name__ if self.owner_class is not None else "BelongsToMany"
        return f"{owner}.{self.name}"

    def pivot_keys(self) -> Tuple[str, str]:
        """(pivot column holding the owner's key, pivot column holding the target's key)."""
        if self._keys is None:
            owner, target, through = self.owner_class, self.target_model, self.through
            if owner is None:
                raise TypeError("BelongsToMany is not attached to a model class")
            pivot_model = None if isinstance(through, str) else through
            label = self._label()
            # With both columns named, nothing needs inferring (and a model
            # related to itself has two foreign keys to the same model).
            owner_key = self.foreign_key or (
                pivot_model is not None and _foreign_key_to(pivot_model, owner, label)
            ) or f"{owner.__name__.lower()}_id"
            target_key = self.related_key or (
                pivot_model is not None and _foreign_key_to(pivot_model, target, label)
            ) or f"{target.__name__.lower()}_id"
            if owner_key == target_key:
                raise ValueError(f"{label}: pass foreign_key= and related_key= to name the two pivot columns")
            for column in (owner_key, target_key):
                if not _IDENTIFIER.match(column) or "." in column:
                    raise ValueError(f"{label}: invalid pivot column {column!r}")
            self._keys = (owner_key, target_key)
        return self._keys

    def __get__(self, instance, owner):
        if instance is None:
            return self
        return ManyToManyAccess(self, instance)

    def _empty(self) -> Any:
        return []

    def _load(self, instance: Any) -> Awaitable[List[Any]]:
        owner_pk = getattr(instance, instance._primary_key_name, None)
        if owner_pk is None:
            return _resolved([])
        hit, value = self._cache_get(instance, owner_pk)
        if hit:
            return _resolved(value)
        return self._lazy(instance, owner_pk, self.pivot_keys()[0])

    async def eager_load(self, instances: List[Any]):
        if not instances:
            return
        pk_name = type(instances[0])._primary_key_name
        await self._eager_load_by(instances, lambda inst: getattr(inst, pk_name, None), self.pivot_keys()[0])

    async def _fetch(self, lookup_column: str, keys: List[Any]) -> Dict[Any, Any]:
        """``{owner key: [targets]}`` with one JOIN through the pivot table."""
        target = self.target_model
        owner_key, target_key = self.pivot_keys()
        pivot, table, pk = self.pivot_table, target.__tablename__, target._primary_key_name
        query = target.query()
        query._joins = [("INNER", pivot, BinaryOp(ColumnRef(target_key, pivot), "=", ColumnRef(pk, table)))]
        query._columns = [f"{table}.*", f"{pivot}.{owner_key} AS {_PIVOT_KEY}"]
        query = query.where(BinaryOp(ColumnRef(owner_key, pivot), "IN", Literal(list(keys))))
        sql, params = query._compile_sql()
        columns, rows = await get_engine().fetch_rows(sql, tuple(params))
        grouped: Dict[Any, List[Any]] = {k: [] for k in keys}
        if not rows:
            return grouped
        position = columns.index(_PIVOT_KEY)
        by_pk: Dict[Any, Any] = {}  # one instance per target row, shared by its owners
        for row, inst in zip(rows, target._hydrate_rows(columns, rows, siblings=False)):
            inst = by_pk.setdefault(getattr(inst, pk, None), inst)
            owner_value = row[position]
            if owner_value in grouped:
                grouped[owner_value].append(inst)
        attach_siblings(list(by_pk.values()))
        return grouped

    # Pivot writes -------------------------------------------------------
    def _target_keys(self, targets: Iterable[Any]) -> List[Any]:
        target = self.target_model
        keys = []
        for item in targets:
            if isinstance(item, target):
                key = getattr(item, target._primary_key_name, None)
                if key is None:
                    raise ValueError(f"{self._label()}: save the {target.__name__} before linking it")
                keys.append(key)
            elif isinstance(item, (list, tuple, set, frozenset)):
                keys.extend(self._target_keys(item))
            else:
                keys.append(item)
        return list(dict.fromkeys(keys))

    def _owner_key(self, instance: Any) -> Any:
        key = getattr(instance, instance._primary_key_name, None)
        if key is None or not instance._persisted:
            raise ValueError(f"{self._label()}: save the {type(instance).__name__} before changing its links")
        return key

    async def _linked(self, owner_value: Any, keys: Optional[List[Any]] = None) -> List[Any]:
        owner_key, target_key = self.pivot_keys()
        sql = f"SELECT {target_key} FROM {self.pivot_table} WHERE {owner_key} = ?"
        params: List[Any] = [owner_value]
        if keys is not None:
            sql += f" AND {target_key} IN ({', '.join('?' * len(keys))})"
            params.extend(keys)
        rows = await get_engine().fetch_all(sql, tuple(params))
        return [row[target_key] for row in rows]

    async def _insert_links(self, owner_value: Any, keys: List[Any], pivot_values: Dict[str, Any]) -> None:
        owner_key, target_key = self.pivot_keys()
        rows = [{**pivot_values, owner_key: owner_value, target_key: key} for key in keys]
        through = self.through
        if not isinstance(through, str):
            await through.bulk_create(rows)  # model defaults and value conversion apply
            return
        columns = list(rows[0])
        for column in columns:
            if not _IDENTIFIER.match(column) or "." in column:
                raise ValueError(f"{self._label()}: invalid pivot column {column!r}")
        values = ", ".join(f"({', '.join('?' * len(columns))})" for _ in rows)
        params = tuple(row[c] for row in rows for c in columns)
        await get_engine().execute(f"INSERT INTO {self.pivot_table} ({', '.join(columns)}) VALUES {values}", params)

    async def _delete_links(self, owner_value: Any, keys: Optional[List[Any]]) -> int:
        owner_key, target_key = self.pivot_keys()
        sql = f"DELETE FROM {self.pivot_table} WHERE {owner_key} = ?"
        params: List[Any] = [owner_value]
        if keys is not None:
            if not keys:
                return 0
            sql += f" AND {target_key} IN ({', '.join('?' * len(keys))})"
            params.extend(keys)
        result = await get_engine().execute(sql, tuple(params))
        from lunarphase.query.builder import _rowcount

        return _rowcount(result)


class ManyToManyAccess:
    """What ``post.tags`` returns: await it for the related rows, or change the links."""

    __slots__ = ("_relation", "_instance")

    def __init__(self, relation: BelongsToMany, instance: Any):
        self._relation = relation
        self._instance = instance

    def __await__(self) -> Generator[Any, None, List[Any]]:
        return self._relation._load(self._instance).__await__()

    def __repr__(self) -> str:
        return f"<{self._relation._label()} of {self._instance!r}>"

    def _done(self) -> None:
        self._instance.clear_relation_cache(self._relation.name)

    async def attach(self, *targets: Any, **pivot_values: Any) -> int:
        """Link targets (instances or keys); returns how many links were added.

        Targets that are already linked are skipped. Keyword arguments set
        extra pivot columns: ``await user.roles.attach(admin, granted_by=1)``.
        """
        relation = self._relation
        owner_value = relation._owner_key(self._instance)
        keys = relation._target_keys(targets)
        if not keys:
            return 0
        async with get_engine().transaction():
            linked = set(await relation._linked(owner_value, keys))
            new = [key for key in keys if key not in linked]
            if new:
                await relation._insert_links(owner_value, new, pivot_values)
        self._done()
        return len(new)

    async def detach(self, *targets: Any) -> int:
        """Unlink targets, or every target when none are given; returns how many links were removed."""
        relation = self._relation
        owner_value = relation._owner_key(self._instance)
        removed = await relation._delete_links(owner_value, relation._target_keys(targets) if targets else None)
        self._done()
        return removed

    async def sync(self, targets: Iterable[Any], **pivot_values: Any) -> Dict[str, List[Any]]:
        """Make ``targets`` the exact set of linked rows.

        Returns the keys that were ``"attached"`` and ``"detached"``;
        ``pivot_values`` apply to the new links.
        """
        relation = self._relation
        owner_value = relation._owner_key(self._instance)
        wanted = relation._target_keys(targets)
        async with get_engine().transaction():
            current = await relation._linked(owner_value)
            current_set, wanted_set = set(current), set(wanted)
            attached = [key for key in wanted if key not in current_set]
            detached = [key for key in dict.fromkeys(current) if key not in wanted_set]
            if detached:
                await relation._delete_links(owner_value, detached)
            if attached:
                await relation._insert_links(owner_value, attached, pivot_values)
        self._done()
        return {"attached": attached, "detached": detached}


def _relation_tree(model: Type[Any], paths: Iterable[str]) -> Dict[str, Tuple[RelationDescriptor, dict]]:
    """``["posts", "posts.comments"]`` -> ``{"posts": (descriptor, {"comments": (descriptor, {})})}``,
    checking that every name is a relation of its model."""
    tree: Dict[str, Tuple[RelationDescriptor, dict]] = {}
    for path in paths:
        level, current = tree, model
        for name in path.split("."):
            descriptor = getattr(current, name, None) if name else None
            if not isinstance(descriptor, RelationDescriptor):
                raise ValueError(f"{current.__name__} has no relation named {name!r}" + (
                    f" (in {path!r})" if "." in path else ""))
            if name not in level:
                level[name] = (descriptor, {})
            level, current = level[name][1], descriptor.target_model
    return tree


async def eager_load_tree(instances: List[Any], tree: Dict[str, Tuple[RelationDescriptor, dict]]) -> None:
    """Load each relation of ``tree`` for ``instances`` with one query, then its children."""
    if not instances:
        return
    for descriptor, children in tree.values():
        await descriptor.eager_load(instances)
        if children:
            await eager_load_tree(descriptor._loaded(instances), children)
