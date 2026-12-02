from __future__ import annotations

import copy
import inspect
import keyword
import sqlite3
import weakref
from functools import lru_cache
from itertools import repeat
from typing import (
    TYPE_CHECKING, Any, Awaitable, Callable, Dict, FrozenSet, Iterable, List, Optional, Tuple, Type, TypeVar, Union,
    cast,
)

from lunarphase._deprecation import warn_deprecated
from lunarphase._rust import rust_attr
from lunarphase.core.fields import DateTimeField, FieldDescriptor, Index, JSONField, PrimaryKeyField, _utc_now
from lunarphase.core.relations import _SiblingGroup, attach_siblings
from lunarphase.core.uow import _in_atomic_commit, current_unit_of_work
from lunarphase.db.engine import DatabaseEngine, get_engine
from lunarphase.query.builder import QueryBuilder

# Deprecated: SQL is built in Python. Per statement the Rust QueryCompiler
# measured ~3x slower, because converting the arguments across the FFI costs
# more than the work (see BENCHMARK.md).
if TYPE_CHECKING:
    RustQueryCompiler: Any
    HAS_RUST_COMPILER: bool
else:
    def __getattr__(name: str) -> Any:
        if name not in ("RustQueryCompiler", "HAS_RUST_COMPILER"):
            raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
        warn_deprecated(f"lunarphase.core.model.{name}", "SQL is built in Python")
        compiler = rust_attr("QueryCompiler")
        return compiler if name == "RustQueryCompiler" else compiler is not None

M = TypeVar("M", bound="Model")


class _Missing:
    """Marks a field that was not loaded (e.g. excluded by select())."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "<missing>"

    def __deepcopy__(self, memo: Any) -> "_Missing":
        return self


_MISSING = _Missing()
# Values of these exact types are immutable and can be shared by a snapshot.
_IMMUTABLE_TYPES = frozenset({type(None), bool, int, float, complex, str, bytes, _Missing})
_MISSING_FOREVER = repeat(_MISSING)  # dict.get default for map() over field names
_RESERVED_NAMES = frozenset({"_snapshot", "_persisted", "_relation_cache", "_sibling_group"})

#: Lifecycle hooks a model can define (plain or ``async`` methods without arguments).
HOOK_NAMES = (
    "before_save", "after_save", "before_create", "after_create", "before_update", "after_update",
    "before_delete", "after_delete", "before_restore", "after_restore",
)
_AFTER_CREATE = frozenset({"after_create", "after_save"})
_AFTER_UPDATE = frozenset({"after_update", "after_save"})
_AFTER_DELETE = frozenset({"after_delete"})
_AFTER_RESTORE = frozenset({"after_restore"})


_F = TypeVar("_F", bound=Callable[..., Any])


def _default_hook(func: _F) -> _F:
    func._lunarphase_default_hook = True  # type: ignore[attr-defined]
    return func


def _snap(value: Any) -> Any:
    """Snapshot copy: share immutable values, deep-copy everything else so
    in-place mutation of the current value is detected as a change."""
    return value if type(value) in _IMMUTABLE_TYPES else copy.deepcopy(value)


def _differs(old: Any, new: Any) -> bool:
    if old is new:
        return False
    if old is _MISSING or new is _MISSING:
        return True
    try:
        return bool(old != new)
    except Exception:
        return True  # objects whose comparison raises (e.g. numpy arrays) count as changed


def _build_hydrator(cls: type, fields: Dict[str, FieldDescriptor]) -> Callable[[Dict[str, Any]], Any]:
    """Generate a straight-line row -> instance function for ``cls``.

    Assigning attributes in a fixed order lets instances share their
    __dict__ keys, which keeps them small; converters run only for fields
    that define ``from_db``; immutable field types are snapshotted by reference.
    """
    namespace: Dict[str, Any] = {"_new": object.__new__, "_cls": cls, "_MISSING": _MISSING, "_snap": _snap, "_setattr": setattr}
    lines = ["def hydrate(row):", "    inst = _new(_cls)", "    get = row.get"]
    snapshot = []
    for i, (name, field) in enumerate(fields.items()):
        var = f"v{i}"
        lines.append(f"    {var} = get({name!r}, _MISSING)")
        if type(field).from_db is not FieldDescriptor.from_db:
            namespace[f"_conv{i}"] = field.from_db
            lines.append(f"    if {var} is not _MISSING: {var} = _conv{i}({var})")
        if name.isidentifier() and not keyword.iskeyword(name):
            lines.append(f"    if {var} is not _MISSING: inst.{name} = {var}")
        else:
            lines.append(f"    if {var} is not _MISSING: _setattr(inst, {name!r}, {var})")
        snapshot.append(var if field._snapshot_by_ref else f"_snap({var})")
    lines.append(f"    inst._snapshot = ({''.join(v + ', ' for v in snapshot)})")
    lines.append("    inst._persisted = True")
    lines.append("    return inst")
    exec("\n".join(lines), namespace)  # noqa: S102 - generated from validated field names
    return namespace["hydrate"]


def _build_row_hydrator(cls: Any, columns: Tuple[str, ...]) -> Callable[..., Any]:
    """Generate ``hydrate(row, group, add_ref)`` for index-accessible rows whose
    columns are ``columns``: no dict per row, and the optional sibling group is
    attached in the same pass."""
    positions: Dict[str, int] = {}
    for index, column in enumerate(columns):
        positions.setdefault(column, index)  # first occurrence wins on duplicates
    namespace: Dict[str, Any] = {
        "_new": object.__new__, "_cls": cls, "_MISSING": _MISSING, "_snap": _snap,
        "_setattr": setattr, "_ref": weakref.ref,
    }
    lines = ["def hydrate(row, group, add_ref):", "    inst = _new(_cls)"]
    snapshot = []
    for i, (name, field) in enumerate(cls._fields.items()):
        if name not in positions:
            snapshot.append("_MISSING")
            continue
        var = f"v{i}"
        if type(field).from_db is not FieldDescriptor.from_db:
            namespace[f"_conv{i}"] = field.from_db
            lines.append(f"    {var} = _conv{i}(row[{positions[name]}])")
        else:
            lines.append(f"    {var} = row[{positions[name]}]")
        if name.isidentifier() and not keyword.iskeyword(name):
            lines.append(f"    inst.{name} = {var}")
        else:
            lines.append(f"    _setattr(inst, {name!r}, {var})")
        snapshot.append(var if field._snapshot_by_ref else f"_snap({var})")
    lines.append(f"    inst._snapshot = ({''.join(v + ', ' for v in snapshot)})")
    lines.append("    inst._persisted = True")
    lines.append("    if group is not None:")
    lines.append("        inst._sibling_group = group")
    lines.append("        add_ref(_ref(inst))")
    lines.append("    return inst")
    exec("\n".join(lines), namespace)  # noqa: S102 - generated from validated field names
    return namespace["hydrate"]


@lru_cache(maxsize=4096)
def _insert_sql(table: str, cols: Tuple[str, ...], dialect: str, pk_name: str) -> str:
    if not cols:
        sql = f"INSERT INTO {table} () VALUES ()" if dialect == "mysql" else f"INSERT INTO {table} DEFAULT VALUES"
    else:
        sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['?'] * len(cols))})"
    if dialect == "postgres":
        sql += f" RETURNING {pk_name}"  # only the generated key, not the whole row
    return sql


@lru_cache(maxsize=4096)
def _update_sql(table: str, cols: Tuple[str, ...], pk_name: str) -> str:
    return f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in cols)} WHERE {pk_name} = ?"


@lru_cache(maxsize=1024)
def _delete_sql(table: str, pk_name: str) -> str:
    return f"DELETE FROM {table} WHERE {pk_name} = ?"


# Rows per MySQL CASE statement: each CASE is scanned row by row, so keep them short.
_CASE_ROWS = 200


@lru_cache(maxsize=1024)
def _case_update_sql(table: str, cols: Tuple[str, ...], pk_name: str, rows: int) -> str:
    """``UPDATE t SET c = CASE pk WHEN ? THEN ? ... END, ... WHERE pk IN (...)``: many
    rows in one statement, for MySQL, where executemany sends UPDATEs one by one."""
    whens = " ".join(["WHEN ? THEN ?"] * rows)
    assignments = ", ".join(f"{col} = CASE {pk_name} {whens} END" for col in cols)
    return f"UPDATE {table} SET {assignments} WHERE {pk_name} IN ({', '.join(['?'] * rows)})"


_UPDATE_HOOKS = frozenset({"before_save", "after_save", "before_update", "after_update"})


async def _write_updates(engine: DatabaseEngine, cls: Any, cols: Tuple[str, ...], objects: List[Any]) -> None:
    """``UPDATE`` the same columns of many rows of ``cls`` with few statements, then
    refresh the instances' snapshots."""
    if len(objects) == 1:
        await objects[0]._update(engine)
        return
    dialect = engine.dialect
    table, pk_name = cls.__tablename__, cls._primary_key_name
    fields = [(col, cls._fields[col]) for col in cols]
    rows = [
        (tuple(field.to_db(obj.__dict__.get(col), dialect) for col, field in fields), obj._pk_for_where())
        for obj in objects
    ]
    if dialect == "mysql":
        size = max(1, min(_CASE_ROWS, 60000 // (2 * len(cols) + 1)))  # placeholders per statement
        for start in range(0, len(rows), size):
            chunk = rows[start:start + size]
            params: List[Any] = []
            for index in range(len(cols)):
                for values, pk in chunk:
                    params += (pk, values[index])
            params.extend(pk for _, pk in chunk)
            await engine.execute(_case_update_sql(table, cols, pk_name, len(chunk)), tuple(params))
    else:
        await engine.execute_many(_update_sql(table, cols, pk_name), [values + (pk,) for values, pk in rows])
    for obj in objects:
        obj._hydrate_snapshot()


async def _save_changed(engine: DatabaseEngine, objects: Iterable[Any], hooks: bool) -> int:
    """Write the changed columns of stored ``objects``, in order. Consecutive
    objects of one model with the same changed columns share statements; an
    object whose primary key changed, or (with ``hooks``) whose model has save
    hooks or its own ``save()``, is written alone. Returns how many were written."""
    written = 0
    run_key: Any = None
    run: List[Any] = []

    async def flush() -> None:
        if run:
            await _write_updates(engine, run_key[0], run_key[1], run)
            run.clear()

    for obj in objects:
        cls = type(obj)
        cols = tuple(obj._changed_fields())
        if not cols:
            continue
        written += 1
        alone = cls._primary_key_name in cols or (
            hooks and (not cls._hooks.isdisjoint(_UPDATE_HOOKS) or cls.save is not Model.save)
        )
        if alone:
            await flush()
            if hooks:
                await obj.save(engine=engine)
            else:
                await obj._update(engine)
            continue
        key = (cls, cols)
        if key != run_key:
            await flush()
            run_key = key
        run.append(obj)
    await flush()
    return written


def _collect_indexes(model_name: str, fields: Dict[str, FieldDescriptor], declared: Any) -> Tuple[Index, ...]:
    """Indexes from ``unique=`` / ``index=`` fields and ``__indexes__``, validated."""
    indexes: List[Index] = []
    for field_name, field in fields.items():
        if field.primary_key:
            continue
        if field.unique:
            indexes.append(Index(field_name, unique=True))
        elif field.index:
            indexes.append(Index(field_name))
    if isinstance(declared, (Index, str)) or not isinstance(declared, (list, tuple)):
        raise TypeError(f"{model_name}.__indexes__ must be a list of Index(...) or column tuples")
    for item in declared:
        if isinstance(item, Index):
            indexes.append(item)
        elif isinstance(item, (list, tuple)):
            indexes.append(Index(*item))
        else:
            raise TypeError(f"{model_name}.__indexes__: expected Index(...) or a tuple of columns, got {item!r}")
    for index in indexes:
        for column in index.columns:
            indexed = fields.get(column)
            if indexed is None:
                raise TypeError(f"{model_name}: index {index!r} names no field {column!r}")
            if isinstance(indexed, JSONField):
                raise TypeError(f"{model_name}: JSON column {column!r} cannot be indexed on every database")
    return tuple(dict.fromkeys(indexes))  # without duplicates, in declaration order


class ModelBase(type):
    #: Concrete (non-abstract) models in definition order; used by the CLI to
    #: discover models for ``make:migration``.
    registry: List[type] = []

    def __new__(mcs, name: str, bases: tuple, attrs: dict):
        is_root = not any(isinstance(base, ModelBase) for base in bases)
        is_abstract = bool(attrs.get("__abstract__", False))
        own_fields = {k: v for k, v in attrs.items() if isinstance(v, FieldDescriptor)}
        declares_pk = any(v.primary_key for v in own_fields.values())

        # Inherited fields; earlier bases win, like normal attribute lookup.
        # Names redefined in this class body (as a field or not) are skipped,
        # and so is an automatic "id" when this class declares its own key.
        inherited: Dict[str, FieldDescriptor] = {}
        for base in reversed(bases):
            for field_name, parent_field in getattr(base, "_fields", {}).items():
                if field_name in attrs or (declares_pk and getattr(parent_field, "_auto_primary_key", False)):
                    continue
                inherited[field_name] = parent_field

        fields: Dict[str, FieldDescriptor] = {}
        # Each subclass gets its own copy of an inherited descriptor so the
        # parent's descriptors keep pointing at the parent class/table.
        for field_name, parent_field in inherited.items():
            clone = copy.copy(parent_field)
            attrs[field_name] = clone
            fields[field_name] = clone
        for key, value in own_fields.items():
            if key in _RESERVED_NAMES:
                raise TypeError(f"{name}.{key}: field name is reserved by LunarPhaseORM")
            for base in bases:
                inherited_attr = getattr(base, key, None)
                if inherited_attr is not None and not isinstance(inherited_attr, FieldDescriptor):
                    # e.g. a column named "first" would hide Model.first()
                    raise TypeError(
                        f"{name}.{key}: field name clashes with {base.__name__}.{key}; rename the field"
                    )
            value.name = key
            fields[key] = value

        own_pk = next((k for k, v in own_fields.items() if v.primary_key), None)
        primary_key_name = own_pk or next((k for k, f in fields.items() if f.primary_key), None)

        # If no primary key is declared or inherited, add PrimaryKeyField 'id'
        # (not on abstract bases: a subclass may declare its own key).
        if primary_key_name is None and not is_root and not is_abstract:
            pk_field = PrimaryKeyField("id")
            pk_field.name = "id"
            pk_field._auto_primary_key = True
            fields = {"id": pk_field, **fields}
            attrs["id"] = pk_field
            primary_key_name = "id"

        soft_delete_column = attrs.get("_soft_delete_column") or next(
            (getattr(base, "_soft_delete_column", None) for base in bases
             if getattr(base, "_soft_delete_column", None)), None)
        if soft_delete_column is not None:
            column_field = fields.get(soft_delete_column)
            if not isinstance(column_field, DateTimeField) or not column_field.nullable:
                raise TypeError(f"{name}.{soft_delete_column}: soft deletes need a nullable DateTimeField")
            fields[soft_delete_column] = fields.pop(soft_delete_column)  # last, like Laravel
            attrs["_soft_delete_column"] = soft_delete_column

        attrs["_fields"] = fields
        attrs["_field_names"] = tuple(fields)
        attrs["_primary_key_name"] = primary_key_name or "id"
        attrs["_pk_index"] = list(fields).index(primary_key_name) if primary_key_name in fields else -1
        # Only fields that actually convert values pay for conversion on hydrate.
        attrs["_from_db_converters"] = {
            k: f.from_db for k, f in fields.items()
            if type(f).from_db is not FieldDescriptor.from_db
        }

        declared = attrs["__indexes__"] if "__indexes__" in attrs else next(
            (getattr(base, "__indexes__") for base in bases if hasattr(base, "__indexes__")), ())
        attrs["_indexes"] = _collect_indexes(name, fields, declared)

        if "__tablename__" not in attrs and not is_root:
            attrs["__tablename__"] = f"{name.lower()}s"

        new_cls: Any = super().__new__(mcs, name, bases, attrs)

        # Bind owner class to descriptors
        for field in fields.values():
            field.owner_class = new_cls
        new_cls._hydrate_row = staticmethod(_build_hydrator(new_cls, fields))
        new_cls._row_hydrators = {}  # per class: column tuple -> generated hydrator
        new_cls._hooks = frozenset(
            hook for hook in HOOK_NAMES
            if not getattr(getattr(new_cls, hook, None), "_lunarphase_default_hook", False)
        )

        if not is_root and not is_abstract:
            ModelBase.registry.append(new_cls)

        return new_cls


class Model(metaclass=ModelBase):
    """Base class for models.

    Field values are ordinary instance attributes (fast to read and write).
    Dirty tracking compares them with ``_snapshot``, a tuple of the values
    as last loaded or saved, aligned with ``_field_names``.
    """

    _fields: Dict[str, FieldDescriptor]
    _field_names: Tuple[str, ...]
    _primary_key_name: str
    _pk_index: int
    _from_db_converters: Dict[str, Callable[[Any], Any]]
    _indexes: Tuple[Index, ...]  # from unique= / index= fields and __indexes__
    _hydrate_row: Callable[..., Any]  # generated per class by ModelBase
    _row_hydrators: Dict[Tuple[str, ...], Callable[..., Any]]
    _hooks: FrozenSet[str]  # the lifecycle hooks this model defines
    #: The column soft deletes set (``deleted_at`` on SoftDeletes models).
    _soft_delete_column: Optional[str] = None
    __tablename__: str
    #: True once the row exists in the database (loaded, inserted or saved).
    _persisted: bool = False
    _snapshot: Tuple[Any, ...] = ()

    def __init__(self, **kwargs: Any):
        fields = self._fields
        unknown = [k for k in kwargs if k not in fields]
        if unknown:
            raise TypeError(
                f"{type(self).__name__}() got unexpected field(s): {', '.join(sorted(unknown))}"
            )
        snapshot = []
        for name, field in fields.items():
            value = kwargs[name] if name in kwargs else field.get_default()
            setattr(self, name, value)
            snapshot.append(_snap(value))
        self._snapshot = tuple(snapshot)
        self._persisted = False

    # ------------------------------------------------------------------
    # Dirty tracking
    # ------------------------------------------------------------------
    def _changed_fields(self) -> List[str]:
        get = self.__dict__.get
        changed = []
        for name, old in zip(self._field_names, self._snapshot):
            new = get(name, _MISSING)
            # Unchanged values are usually the very object in the snapshot.
            if new is not old and _differs(old, new):
                changed.append(name)
        return changed

    @property
    def is_dirty(self) -> bool:
        # Fast path, run for every tracked instance on commit: tuple equality
        # checks identity first, then ==, like _differs().
        try:
            if tuple(map(self.__dict__.get, self._field_names, _MISSING_FOREVER)) == self._snapshot:
                return False
        except Exception:
            pass  # e.g. numpy arrays: compare field by field below
        get = self.__dict__.get
        for name, old in zip(self._field_names, self._snapshot):
            new = get(name, _MISSING)
            if new is not old and _differs(old, new):
                return True
        return False

    def get_dirty_changes(self) -> Dict[str, Any]:
        current = self.__dict__
        return {name: current.get(name) for name in self._changed_fields()}

    def discard_changes(self) -> None:
        """Revert unsaved attribute changes back to the last saved/loaded state."""
        current = self.__dict__
        for name, old in zip(self._field_names, self._snapshot):
            if old is _MISSING:
                current.pop(name, None)
            elif _differs(old, current.get(name, _MISSING)):
                current[name] = _snap(old)  # a copy, so later mutation leaves the snapshot intact

    def clear_relation_cache(self, *names: str) -> None:
        """Forget loaded relations (all, or the given names) so the next access queries again."""
        cache = self.__dict__.get("_relation_cache")
        if not cache:
            return
        if names:
            for name in names:
                cache.pop(name, None)
        else:
            cache.clear()

    def _hydrate_snapshot(self):
        current = self.__dict__
        self._snapshot = tuple(_snap(current.get(name, _MISSING)) for name in self._field_names)

    @classmethod
    def hydrate(cls: Type[M], row: Dict[str, Any]) -> M:
        """Build a stored instance from a database row (columns that are not fields are ignored)."""
        return cls._hydrate_row(row)

    @classmethod
    def _hydrate_rows(cls: Type[M], columns: Tuple[str, ...], rows: Any, siblings: bool = True) -> List[M]:
        """Hydrate index-accessible driver rows (see ``DatabaseEngine.fetch_rows``)."""
        if not rows:
            return []
        hydrators = cls._row_hydrators
        hydrate = hydrators.get(columns)
        if hydrate is None:
            if len(hydrators) > 256:
                hydrators.clear()  # unbounded column combinations (raw SQL); keep the cache small
            hydrate = hydrators[columns] = _build_row_hydrator(cls, columns)

        uow = current_unit_of_work()
        if uow is None:
            if siblings and len(rows) > 1:
                group = _SiblingGroup()
                add_ref = group._refs.append
                return [hydrate(row, group, add_ref) for row in rows]
            return [hydrate(row, None, None) for row in rows]

        # Inside a Unit of Work: one instance per primary key (identity map).
        pk_pos = columns.index(cls._primary_key_name) if cls._primary_key_name in columns else None
        instances = uow._load_rows(cls, rows, pk_pos, hydrate)
        if siblings:
            attach_siblings(instances, dedupe=True)
        return instances

    # ------------------------------------------------------------------
    # Query shortcuts
    # ------------------------------------------------------------------
    @classmethod
    def query(cls: Type[M]) -> QueryBuilder[M]:
        return QueryBuilder(cls)

    @classmethod
    def where(cls: Type[M], *conditions: Any, **kwargs: Any) -> QueryBuilder[M]:
        return QueryBuilder(cls).where(*conditions, **kwargs)

    @classmethod
    def select(cls: Type[M], *fields: Any) -> QueryBuilder[M]:
        return QueryBuilder(cls).select(*fields)

    @classmethod
    def order_by(cls: Type[M], field: Any, direction: str = "asc", nulls: Optional[str] = None) -> QueryBuilder[M]:
        return QueryBuilder(cls).order_by(field, direction, nulls=nulls)

    @classmethod
    def with_relations(cls: Type[M], *relations: str) -> QueryBuilder[M]:
        return QueryBuilder(cls).with_relations(*relations)

    @classmethod
    def all(cls: Type[M]) -> Awaitable[List[M]]:
        return QueryBuilder(cls).all()

    @classmethod
    def first(cls: Type[M]) -> Awaitable[Optional[M]]:
        return QueryBuilder(cls).first()

    @classmethod
    def to_pydantic(
        cls,
        mode: str = "read",
        *,
        name: Optional[str] = None,
        include: Optional[Union[str, Iterable[str]]] = None,
        exclude: Optional[Union[str, Iterable[str]]] = None,
    ) -> type:
        """A Pydantic v2 model for this model's fields (needs the ``pydantic`` extra).

        * ``"read"``: every field, for responses; validates instances
          directly (``UserOut.model_validate(user)``, FastAPI ``response_model``).
        * ``"create"``: for request bodies; an auto-increment primary key is left out.
        * ``"update"``: for PATCH bodies; every field optional, primary keys
          left out. ``body.model_dump(exclude_unset=True)`` gives the sent fields.

        Defaults, nullability and ``VARCHAR(n)`` lengths carry over. The
        default name is ``User`` / ``UserCreate`` / ``UserUpdate``; pass
        ``name=`` when making several schemas of one mode. Relations are not
        included. Repeated calls return the same class.
        """
        from lunarphase.integrations.pydantic import model_schema

        return model_schema(cls, mode, name=name, include=include, exclude=exclude)

    @classmethod
    async def create(cls: Type[M], **kwargs: Any) -> M:
        instance = cls(**kwargs)
        await instance.save()
        return instance

    @classmethod
    async def raw(cls: Type[M], sql: str, params: Iterable[Any] = ()) -> List[M]:
        """Run a raw SELECT (``?`` placeholders) and hydrate the rows as instances.

        The SQL text is sent verbatim; pass values through ``params``.
        """
        columns, rows = await get_engine().fetch_rows(sql, tuple(params))
        return cls._hydrate_rows(columns, rows)

    @classmethod
    async def bulk_create(
        cls: Type[M],
        objs: Iterable[Union[M, Dict[str, Any]]],
        batch_size: Optional[int] = None,
    ) -> List[M]:
        """Insert many rows with multi-row ``INSERT`` statements in one transaction.

        Accepts instances or dicts of field values and returns the instances.
        Generated primary keys are set on PostgreSQL and SQLite (3.35+, older
        versions insert row by row); MySQL cannot return them, so there the
        instances keep ``None`` and must be reloaded before ``save()``/``delete()``.
        Either every object supplies its primary key or none does.
        """
        instances = [obj if isinstance(obj, cls) else cls(**cast(Dict[str, Any], obj)) for obj in objs]
        if not instances:
            return []
        engine = get_engine()
        dialect = engine.dialect
        pk_name = cls._primary_key_name
        rows = [inst._field_values() for inst in instances]
        with_pk = [row.get(pk_name) is not None for row in rows]
        if any(with_pk) and not all(with_pk):
            raise ValueError("bulk_create(): either all objects or none of them must have a primary key")
        include_pk = all(with_pk)
        cols = [c for c in cls._fields if include_pk or c != pk_name]
        returning = not include_pk and (
            dialect == "postgres" or (dialect == "sqlite" and sqlite3.sqlite_version_info >= (3, 35))
        )
        row_by_row = not cols or (dialect == "sqlite" and not include_pk and not returning)
        size = batch_size or max(1, 999 // max(1, len(cols)))  # stay under SQLite's parameter limit

        async with engine.transaction():
            for start in range(0, len(instances), size):
                chunk = instances[start:start + size]
                if row_by_row:
                    for inst in chunk:
                        await inst._insert(engine)
                    continue
                chunk_rows = rows[start:start + size]
                values_sql = ", ".join(f"({', '.join(['?'] * len(cols))})" for _ in chunk)
                sql = f"INSERT INTO {cls.__tablename__} ({', '.join(cols)}) VALUES {values_sql}"
                params = tuple(cls._fields[c].to_db(row[c], dialect) for row in chunk_rows for c in cols)
                if returning:
                    returned = await engine.fetch_all(f"{sql} RETURNING {pk_name}", params)
                    for inst, ret in zip(chunk, returned):
                        setattr(inst, pk_name, ret[pk_name])
                else:
                    await engine.execute(sql, params)
                for inst in chunk:
                    inst._persisted = True
                    inst._hydrate_snapshot()
        return instances

    # ------------------------------------------------------------------
    # Lifecycle hooks: override any of these in a model, as plain or
    # ``async`` methods. They run around save(), create(), delete() and
    # restore() (not bulk_create(), query.update() or query.delete()).
    # Raising in a hook stops the operation.
    # ------------------------------------------------------------------
    @_default_hook
    def before_save(self) -> Any:
        """Before every save(): inserts and updates."""

    @_default_hook
    def after_save(self) -> Any:
        """After every save() that wrote the row."""

    @_default_hook
    def before_create(self) -> Any:
        """Before the row is inserted (after before_save)."""

    @_default_hook
    def after_create(self) -> Any:
        """After the row is inserted (before after_save)."""

    @_default_hook
    def before_update(self) -> Any:
        """Before a changed row is updated (after before_save)."""

    @_default_hook
    def after_update(self) -> Any:
        """After the row is updated (before after_save)."""

    @_default_hook
    def before_delete(self) -> Any:
        """Before delete(), force_delete() and soft deletes."""

    @_default_hook
    def after_delete(self) -> Any:
        """After delete(), force_delete() and soft deletes."""

    @_default_hook
    def before_restore(self) -> Any:
        """Before a soft-deleted row is restored."""

    @_default_hook
    def after_restore(self) -> Any:
        """After a soft-deleted row is restored."""

    async def _call_hook(self, name: str) -> None:
        if name in self._hooks:
            result = getattr(self, name)()
            if inspect.isawaitable(result):
                await result

    async def _atomically(self, engine: DatabaseEngine, after_hooks: FrozenSet[str],
                          steps: Callable[[], Awaitable[bool]]) -> bool:
        """Run ``steps`` (a write and its hooks) in one transaction when an
        ``after_*`` hook could fail once the row is written; on failure the
        instance is restored too."""
        if self._hooks.isdisjoint(after_hooks) or _in_atomic_commit.get():
            return await steps()
        memento = self._memento()
        try:
            async with engine.transaction():
                return await steps()
        except BaseException:
            self._restore(memento)
            raise

    @classmethod
    async def bulk_update(cls: Type[M], objects: Iterable[M]) -> int:
        """Save the changed columns of many stored instances with few statements.

        Instances whose changes touch the same columns share one batched
        ``UPDATE`` (``executemany`` on SQLite and PostgreSQL, ``CASE`` statements
        on MySQL), all in one transaction. Unchanged instances are skipped, and
        model hooks do not run (as for ``bulk_create()``). Returns how many
        instances were written. Inside ``async with UnitOfWork().begin()`` the
        commit batches the same way, with hooks.
        """
        instances = list(dict.fromkeys(objects))
        for obj in instances:
            if not isinstance(obj, cls):
                raise TypeError(f"{cls.__name__}.bulk_update() got {obj!r}")
            if not obj._persisted:
                raise ValueError(f"{cls.__name__}.bulk_update(): {obj!r} is not stored yet; use save() or bulk_create()")
        if not instances:
            return 0
        engine = get_engine()
        mementos = [(obj, obj._memento()) for obj in instances]
        try:
            async with engine.transaction():
                return await _save_changed(engine, instances, hooks=False)
        except BaseException:
            for obj, memento in mementos:
                obj._restore(memento)  # the database rolled back: so do the snapshots
            raise

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    def _field_values(self) -> Dict[str, Any]:
        """Loaded field values, in declaration order."""
        current = self.__dict__
        return {name: current[name] for name in self._field_names if name in current}

    def _pk_for_where(self) -> Any:
        """Primary key identifying the stored row (the saved value if the PK was edited)."""
        pk_name = self._primary_key_name
        current = self.__dict__.get(pk_name)
        index = self._pk_index
        saved = self._snapshot[index] if 0 <= index < len(self._snapshot) else _MISSING
        pk_val = saved if saved is not _MISSING and _differs(saved, current) else current
        if pk_val is None:
            # e.g. created by bulk_create() on MySQL, which cannot return ids.
            raise ValueError(
                f"{type(self).__name__} is stored but has no {pk_name!r} value; reload it from the database first"
            )
        return pk_val

    async def save(self, engine: Optional[DatabaseEngine] = None) -> bool:
        """Insert a new row or update the changed columns; returns whether SQL ran."""
        engine = engine or get_engine()
        if self._hooks:
            return await self._save_with_hooks(engine)
        if not self._persisted:
            await self._insert(engine)
            return True
        return await self._update(engine)

    async def _save_with_hooks(self, engine: DatabaseEngine) -> bool:
        creating = not self._persisted

        async def steps() -> bool:
            await self._call_hook("before_save")
            if creating:
                await self._call_hook("before_create")
                await self._insert(engine)
                await self._call_hook("after_create")
            else:
                if "before_update" in self._hooks and self.is_dirty:
                    await self._call_hook("before_update")
                if not await self._update(engine):
                    return False  # nothing changed: no after_* hooks
                await self._call_hook("after_update")
            await self._call_hook("after_save")
            return True

        return await self._atomically(engine, _AFTER_CREATE if creating else _AFTER_UPDATE, steps)

    async def _insert(self, engine: DatabaseEngine) -> None:
        pk_name = self._primary_key_name
        data = self._field_values()
        pk_provided = data.get(pk_name) is not None
        cols = tuple(c for c in data if pk_provided or c != pk_name)
        dialect = engine.dialect
        fields = self._fields
        vals = tuple(fields[c].to_db(data[c], dialect) for c in cols)

        sql = _insert_sql(self.__tablename__, cols, dialect, pk_name)
        last_id = await engine.execute_insert(sql, vals, pk_name=pk_name)
        # Only adopt the generated id when the caller did not supply one
        # (SQLite's lastrowid is the rowid, not a user-provided text key).
        if not pk_provided and last_id is not None and pk_name in fields:
            setattr(self, pk_name, last_id)
        self._persisted = True
        self._hydrate_snapshot()

    async def _update(self, engine: DatabaseEngine) -> bool:
        cols = tuple(self._changed_fields())
        if not cols:
            return False  # Zero unnecessary SQL execution

        current = self.__dict__
        dialect = engine.dialect
        fields = self._fields
        vals = [fields[c].to_db(current.get(c), dialect) for c in cols]
        vals.append(self._pk_for_where())  # Primary key parameter for WHERE clause

        sql = _update_sql(self.__tablename__, cols, self._primary_key_name)
        await engine.execute(sql, tuple(vals))
        self._hydrate_snapshot()
        return True

    async def delete(self, engine: Optional[DatabaseEngine] = None) -> bool:
        """Delete the row (soft-delete it on SoftDeletes models); returns whether SQL ran."""
        if not self._persisted:
            return False
        return await self._delete_row(engine or get_engine())

    async def _delete_row(self, engine: DatabaseEngine) -> bool:
        async def steps() -> bool:
            await self._call_hook("before_delete")
            await engine.execute(_delete_sql(self.__tablename__, self._primary_key_name), (self._pk_for_where(),))
            self._persisted = False  # a later save() inserts the row again
            await self._call_hook("after_delete")
            return True

        if not self._hooks:
            return await steps()
        return await self._atomically(engine, _AFTER_DELETE, steps)

    async def _write_column(self, engine: DatabaseEngine, name: str, value: Any) -> None:
        """``UPDATE`` one column of the stored row, leaving other unsaved changes unsaved."""
        field = self._fields[name]
        sql = _update_sql(self.__tablename__, (name,), self._primary_key_name)
        await engine.execute(sql, (field.to_db(value, engine.dialect), self._pk_for_where()))
        setattr(self, name, value)
        index = self._field_names.index(name)
        snapshot = list(self._snapshot)
        snapshot[index] = _snap(value)
        self._snapshot = tuple(snapshot)

    # ------------------------------------------------------------------
    # Unit of Work support
    # ------------------------------------------------------------------
    def _memento(self) -> Tuple[bool, Tuple[Any, ...], Tuple[Any, ...]]:
        """In-memory state to put back when a transaction that wrote this instance rolls back."""
        values = tuple(map(self.__dict__.get, self._field_names, _MISSING_FOREVER))
        return (self._persisted, self._snapshot, values)

    def _restore(self, memento: Tuple[bool, Tuple[Any, ...], Tuple[Any, ...]]) -> None:
        persisted, snapshot, values = memento
        self._persisted = persisted
        current = self.__dict__
        for name, value in zip(self._field_names, values):
            if value is _MISSING:
                current.pop(name, None)
            else:
                current[name] = value
        self._snapshot = snapshot

    def __repr__(self) -> str:
        pk_name = self._primary_key_name
        return f"<{self.__class__.__name__} {pk_name}={getattr(self, pk_name, None)}>"


class SoftDeletes(Model):
    """Base for models whose rows are kept when deleted (like Laravel's ``SoftDeletes``).

    ``delete()`` sets ``deleted_at`` (UTC) instead of removing the row, and
    queries leave such rows out unless ``with_trashed()`` / ``only_trashed()``
    is used. ``restore()`` brings a row back; ``force_delete()`` removes it.
    """

    __abstract__ = True
    _soft_delete_column = "deleted_at"
    deleted_at = DateTimeField()

    @property
    def trashed(self) -> bool:
        """Whether the row is soft-deleted."""
        return self.__dict__.get("deleted_at") is not None

    @classmethod
    def with_trashed(cls: Type[M]) -> QueryBuilder[M]:
        """A query that includes soft-deleted rows."""
        return QueryBuilder(cls).with_trashed()

    @classmethod
    def only_trashed(cls: Type[M]) -> QueryBuilder[M]:
        """A query for soft-deleted rows only."""
        return QueryBuilder(cls).only_trashed()

    async def _delete_row(self, engine: DatabaseEngine) -> bool:
        async def steps() -> bool:
            await self._call_hook("before_delete")
            await self._write_column(engine, "deleted_at", _utc_now())
            await self._call_hook("after_delete")
            return True

        if not self._hooks:
            return await steps()
        return await self._atomically(engine, _AFTER_DELETE, steps)

    async def force_delete(self, engine: Optional[DatabaseEngine] = None) -> bool:
        """Remove the row for good (runs the delete hooks)."""
        if not self._persisted:
            return False
        return await Model._delete_row(self, engine or get_engine())

    async def restore(self, engine: Optional[DatabaseEngine] = None) -> bool:
        """Clear ``deleted_at``; returns False when the row is not soft-deleted."""
        if not self._persisted or not self.trashed:
            return False
        engine = engine or get_engine()

        async def steps() -> bool:
            await self._call_hook("before_restore")
            await self._write_column(engine, "deleted_at", None)
            await self._call_hook("after_restore")
            return True

        if not self._hooks:
            return await steps()
        return await self._atomically(engine, _AFTER_RESTORE, steps)
