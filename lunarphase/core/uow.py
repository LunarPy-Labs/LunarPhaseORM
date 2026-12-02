import contextvars
from collections.abc import MutableSet
from typing import Any, Dict, Iterator, List, Optional, Tuple, Type

from lunarphase.db.engine import DatabaseEngine, get_engine

_current_uow: "contextvars.ContextVar[Optional[UnitOfWork]]" = contextvars.ContextVar(
    "lunarphase_current_uow", default=None
)


#: True while UnitOfWork.commit() writes: its transaction already makes each
#: write and its model hooks atomic, so they need no savepoint of their own.
_in_atomic_commit: "contextvars.ContextVar[bool]" = contextvars.ContextVar("lunarphase_atomic_commit", default=False)


def current_unit_of_work() -> Optional["UnitOfWork"]:
    """The UnitOfWork whose ``begin()`` block the current task is running in."""
    return _current_uow.get()


class _OrderedSet(MutableSet):
    """Insertion-ordered set, so commits write rows in registration order
    (e.g. a parent row before the child that references it)."""

    def __init__(self):
        self._items: Dict[Any, None] = {}

    def __contains__(self, item: Any) -> bool:
        return item in self._items

    def __iter__(self) -> Iterator[Any]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def add(self, item: Any) -> None:
        self._items[item] = None

    def discard(self, item: Any) -> None:
        self._items.pop(item, None)

    def clear(self) -> None:
        self._items.clear()

    def __repr__(self) -> str:
        return f"{{{', '.join(map(repr, self._items))}}}"


class IdentityMap:
    """Identity Map pattern ensuring single in-memory instance per DB row."""
    def __init__(self):
        self._map: Dict[Tuple[Type[Any], Any], Any] = {}

    def get(self, model_cls: Type[Any], pk: Any) -> Optional[Any]:
        return self._map.get((model_cls, pk))

    def register(self, instance: Any):
        pk_name = instance._primary_key_name
        pk_val = getattr(instance, pk_name, None)
        if pk_val is not None:
            self._map[(instance.__class__, pk_val)] = instance

    def remove(self, instance: Any):
        pk_name = instance._primary_key_name
        pk_val = getattr(instance, pk_name, None)
        if pk_val is not None:
            self._map.pop((instance.__class__, pk_val), None)

    def clear(self):
        self._map.clear()


class UnitOfWork:
    """Unit of Work & Session transaction manager.

    Inside ``async with uow.begin():``

    * queries return one shared instance per row (identity map), and
    * instances loaded there are tracked: if modified, they are saved on commit.

    ``commit()`` writes all inserts, updates and deletes in one database
    transaction. If it fails, nothing is written and the in-memory objects are
    restored to their pre-commit state.
    """
    def __init__(self, engine: Optional[DatabaseEngine] = None):
        self._engine = engine
        self.identity_map = IdentityMap()
        self.new_objects = _OrderedSet()
        self.dirty_objects = _OrderedSet()
        self.deleted_objects = _OrderedSet()
        self._loaded = _OrderedSet()
        self._in_transaction = False

    @property
    def engine(self) -> DatabaseEngine:
        # Resolved lazily so a UnitOfWork can be created before create_engine().
        return self._engine or get_engine()

    @engine.setter
    def engine(self, value: Optional[DatabaseEngine]) -> None:
        self._engine = value

    def register_new(self, instance: Any):
        self.new_objects.add(instance)

    def register_dirty(self, instance: Any):
        if instance not in self.new_objects:
            self.dirty_objects.add(instance)

    def register_deleted(self, instance: Any):
        if instance in self.new_objects:
            self.new_objects.remove(instance)
        else:
            self.dirty_objects.discard(instance)
            self.deleted_objects.add(instance)

    def _load(self, model_cls: Type[Any], row: Dict[str, Any]) -> Any:
        """Hydrate a row dict through the identity map."""
        return self._load_with(model_cls, row.get(model_cls._primary_key_name), lambda: model_cls.hydrate(row))

    def _load_with(self, model_cls: Type[Any], pk: Any, make: Any) -> Any:
        """Return the session's instance for ``pk``, creating it with ``make()`` if needed."""
        instance = self.identity_map.get(model_cls, pk) if pk is not None else None
        if instance is None:
            instance = make()
            self.identity_map.register(instance)
        self._loaded.add(instance)
        return instance

    def _load_rows(self, model_cls: Type[Any], rows: Any, pk_pos: Optional[int], hydrate: Any) -> List[Any]:
        """``_load_with`` for many driver rows: the session's instance for each
        row's primary key (at ``pk_pos``), hydrating the rows not seen yet."""
        identities = self.identity_map._map
        tracked = self._loaded._items
        pk_name = model_cls._primary_key_name
        instances: List[Any] = []
        append = instances.append
        for row in rows:
            pk = row[pk_pos] if pk_pos is not None else None
            instance = identities.get((model_cls, pk)) if pk is not None else None
            if instance is None:
                instance = hydrate(row, None, None)
                key = instance.__dict__.get(pk_name)
                if key is not None:
                    identities[(model_cls, key)] = instance
            tracked[instance] = None
            append(instance)
        return instances

    async def commit(self):
        """Flushes all changes atomically.

        Instances stay tracked afterwards: changes made after a commit are
        written by the next one (or discarded by ``rollback()``).
        """
        engine = self.engine
        new = list(self.new_objects)
        deleted = list(self.deleted_objects)
        skip = set(map(id, new)) | set(map(id, deleted))
        candidates = dict.fromkeys([*self.dirty_objects, *self._loaded]) if self.dirty_objects else self._loaded
        dirty = [obj for obj in candidates if obj.is_dirty and id(obj) not in skip]
        if not (new or dirty or deleted):
            self._clear_registrations()  # nothing to write: no BEGIN / COMMIT round trips
            return

        mementos = [(obj, obj._memento()) for obj in (*new, *dirty, *deleted)]
        token = _in_atomic_commit.set(True)
        try:
            async with engine.transaction():
                for obj in new:
                    await obj.save(engine=engine)
                # Changed rows share batched UPDATEs where they can (hooks still run).
                from lunarphase.core.model import _save_changed

                await _save_changed(engine, dirty, hooks=True)
                for obj in deleted:
                    await obj.delete(engine=engine)
        except BaseException:
            # The database rolled back; undo generated ids / snapshots too, and
            # keep the registrations so the commit can be retried.
            for obj, memento in mementos:
                obj._restore(memento)
            raise
        finally:
            _in_atomic_commit.reset(token)

        for obj in new:
            self.identity_map.register(obj)
            self._loaded.add(obj)
        for obj in deleted:
            self.identity_map.remove(obj)
            self._loaded.discard(obj)
        self._clear_registrations()

    async def rollback(self):
        """Discards pending registrations and reverts unsaved changes on
        tracked (registered dirty or loaded) instances, which stay tracked."""
        for obj in dict.fromkeys([*self.dirty_objects, *self._loaded]):
            if obj._persisted:
                obj.discard_changes()
        self._clear_registrations()

    def _clear_registrations(self) -> None:
        self.new_objects.clear()
        self.dirty_objects.clear()
        self.deleted_objects.clear()

    def clear(self):
        """Forget every registration and stop tracking loaded instances."""
        self.new_objects.clear()
        self.dirty_objects.clear()
        self.deleted_objects.clear()
        self._loaded.clear()

    def begin(self) -> "SessionTransactionContext":
        return SessionTransactionContext(self)


class SessionTransactionContext:
    def __init__(self, uow: UnitOfWork):
        self.uow = uow
        self._token: Optional[contextvars.Token] = None

    async def __aenter__(self) -> UnitOfWork:
        self.uow._in_transaction = True
        self._token = _current_uow.set(self.uow)
        return self.uow

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        try:
            if exc_type is not None:
                await self.uow.rollback()
            else:
                await self.uow.commit()
        finally:
            if self._token is not None:
                _current_uow.reset(self._token)
                self._token = None
            self.uow._in_transaction = False
        return False  # never swallow exceptions
