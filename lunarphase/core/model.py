from __future__ import annotations

import copy
import sqlite3
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple, Type, TypeVar, Union, cast

from lunarphase._rust import rust_attr
from lunarphase.core.fields import FieldDescriptor, PrimaryKeyField
from lunarphase.core.state import create_state_tracker
from lunarphase.core.relations import attach_siblings
from lunarphase.core.uow import current_unit_of_work
from lunarphase.db.engine import DatabaseEngine, get_engine
from lunarphase.query.builder import QueryBuilder

RustQueryCompiler = rust_attr("QueryCompiler")
HAS_RUST_COMPILER = RustQueryCompiler is not None
_COMPILER = RustQueryCompiler() if HAS_RUST_COMPILER else None

M = TypeVar("M", bound="Model")


class ModelBase(type):
    #: Concrete (non-abstract) models in definition order; used by the CLI to
    #: discover models for ``make:migration``.
    registry: List[type] = []

    def __new__(mcs, name: str, bases: tuple, attrs: dict):
        is_root = not any(isinstance(base, ModelBase) for base in bases)
        is_abstract = bool(attrs.get("__abstract__", False))
        own_fields = {k: v for k, v in attrs.items() if isinstance(v, FieldDescriptor)}

        # Inherited fields; earlier bases win, like normal attribute lookup.
        # Names redefined in this class body (as a field or not) are skipped.
        inherited: Dict[str, FieldDescriptor] = {}
        for base in reversed(bases):
            for field_name, parent_field in getattr(base, "_fields", {}).items():
                if field_name not in attrs:
                    inherited[field_name] = parent_field

        fields: Dict[str, FieldDescriptor] = {}
        # Each subclass gets its own copy of an inherited descriptor so the
        # parent's descriptors keep pointing at the parent class/table.
        for field_name, parent_field in inherited.items():
            clone = copy.copy(parent_field)
            attrs[field_name] = clone
            fields[field_name] = clone
        for key, value in own_fields.items():
            value.name = key
            fields[key] = value

        own_pk = next((k for k, v in own_fields.items() if v.primary_key), None)
        primary_key_name = own_pk or next((k for k, f in fields.items() if f.primary_key), None)

        # If no primary key is declared or inherited, add PrimaryKeyField 'id'
        if primary_key_name is None and not is_root:
            pk_field = PrimaryKeyField("id")
            pk_field.name = "id"
            fields = {"id": pk_field, **fields}
            attrs["id"] = pk_field
            primary_key_name = "id"

        attrs["_fields"] = fields
        attrs["_primary_key_name"] = primary_key_name or "id"
        # Only fields that actually convert values pay for conversion on hydrate.
        attrs["_from_db_converters"] = {
            k: f.from_db for k, f in fields.items()
            if type(f).from_db is not FieldDescriptor.from_db
        }

        if "__tablename__" not in attrs and not is_root:
            attrs["__tablename__"] = f"{name.lower()}s"

        new_cls = super().__new__(mcs, name, bases, attrs)

        # Bind owner class to descriptors
        for field in fields.values():
            field.owner_class = new_cls

        if not is_root and not is_abstract:
            ModelBase.registry.append(new_cls)

        return new_cls


class Model(metaclass=ModelBase):
    _fields: Dict[str, FieldDescriptor]
    _primary_key_name: str
    _from_db_converters: Dict[str, Callable[[Any], Any]]
    __tablename__: str
    #: True once the row exists in the database (loaded, inserted or saved).
    _persisted: bool = False

    def __init__(self, **kwargs: Any):
        unknown = [k for k in kwargs if k not in self._fields]
        if unknown:
            raise TypeError(
                f"{type(self).__name__}() got unexpected field(s): {', '.join(sorted(unknown))}"
            )
        self._state = create_state_tracker()
        self._persisted = False
        initial_data = {
            name: kwargs[name] if name in kwargs else field.get_default()
            for name, field in self._fields.items()
        }
        self._state.set_initial_state(initial_data)

    @property
    def is_dirty(self) -> bool:
        return self._state.is_dirty()

    def get_dirty_changes(self) -> Dict[str, Any]:
        return self._state.get_dirty_changes()

    def discard_changes(self) -> None:
        """Revert unsaved attribute changes back to the last saved/loaded state."""
        self._state.revert_changes()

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
        self._state.hydrate_snapshot()

    @classmethod
    def hydrate(cls: Type[M], row: Dict[str, Any]) -> M:
        converters = cls._from_db_converters
        if converters:
            row = dict(row)
            for key, convert in converters.items():
                if key in row:
                    row[key] = convert(row[key])
        instance = cls.__new__(cls)
        instance._state = create_state_tracker()
        instance._state.set_initial_state(row)
        instance._persisted = True
        return instance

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
    def order_by(cls: Type[M], field: Any, direction: str = "asc") -> QueryBuilder[M]:
        return QueryBuilder(cls).order_by(field, direction)

    @classmethod
    def with_relations(cls: Type[M], *relations: str) -> QueryBuilder[M]:
        return QueryBuilder(cls).with_relations(*relations)

    @classmethod
    def all(cls: Type[M]):
        return QueryBuilder(cls).all()

    @classmethod
    def first(cls: Type[M]):
        return QueryBuilder(cls).first()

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
        rows = await get_engine().fetch_all(sql, tuple(params))
        uow = current_unit_of_work()
        if uow is not None:
            instances = [uow._load(cls, row) for row in rows]
        else:
            instances = [cls.hydrate(row) for row in rows]
        attach_siblings(instances, dedupe=uow is not None)
        return instances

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
        rows = [inst._state.get_current_dict() for inst in instances]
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
                        inst._state.set_field(pk_name, ret[pk_name])
                else:
                    await engine.execute(sql, params)
                for inst in chunk:
                    inst._persisted = True
                    inst._hydrate_snapshot()
        return instances

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    def _pk_for_where(self) -> Any:
        """Primary key identifying the stored row (the saved value if the PK was edited)."""
        pk_name = self._primary_key_name
        if pk_name in self._state.dirty_fields():
            pk_val = self._state.get_snapshot_dict().get(pk_name)
        else:
            pk_val = self._state.get_field(pk_name)
        if pk_val is None:
            # e.g. created by bulk_create() on MySQL, which cannot return ids.
            raise ValueError(
                f"{type(self).__name__} is stored but has no {pk_name!r} value; reload it from the database first"
            )
        return pk_val

    async def save(self, engine: Optional[DatabaseEngine] = None) -> bool:
        engine = engine or get_engine()
        if not self._persisted:
            await self._insert(engine)
            return True
        return await self._update(engine)

    async def _insert(self, engine: DatabaseEngine) -> None:
        pk_name = self._primary_key_name
        data = self._state.get_current_dict()
        pk_provided = data.get(pk_name) is not None
        cols = [c for c in self._fields if c in data and (pk_provided or c != pk_name)]
        dialect = engine.dialect
        vals = [self._fields[c].to_db(data[c], dialect) for c in cols]

        if not cols:
            if dialect == "mysql":
                sql = f"INSERT INTO {self.__tablename__} () VALUES ()"
            else:
                sql = f"INSERT INTO {self.__tablename__} DEFAULT VALUES"
        elif HAS_RUST_COMPILER:
            sql = _COMPILER.compile_insert(self.__tablename__, cols, dialect)
        else:
            ph = ", ".join(["?"] * len(cols))
            sql = f"INSERT INTO {self.__tablename__} ({', '.join(cols)}) VALUES ({ph})"

        last_id = await engine.execute_insert(sql, tuple(vals), pk_name=pk_name)
        # Only adopt the generated id when the caller did not supply one
        # (SQLite's lastrowid is the rowid, not a user-provided text key).
        if not pk_provided and last_id is not None and pk_name in self._fields:
            self._state.set_field(pk_name, last_id)
        self._persisted = True
        self._hydrate_snapshot()

    async def _update(self, engine: DatabaseEngine) -> bool:
        changes = {k: v for k, v in self._state.get_dirty_changes().items() if k in self._fields}
        if not changes:
            return False  # Zero unnecessary SQL execution

        pk_name = self._primary_key_name
        dialect = engine.dialect
        cols = list(changes.keys())
        vals = [self._fields[c].to_db(changes[c], dialect) for c in cols]
        vals.append(self._pk_for_where())  # Primary key parameter for WHERE clause

        if HAS_RUST_COMPILER:
            sql = _COMPILER.compile_update(self.__tablename__, cols, pk_name, dialect)
        else:
            set_str = ", ".join([f"{c} = ?" for c in cols])
            sql = f"UPDATE {self.__tablename__} SET {set_str} WHERE {pk_name} = ?"

        await engine.execute(sql, tuple(vals))
        self._hydrate_snapshot()
        return True

    async def delete(self, engine: Optional[DatabaseEngine] = None) -> bool:
        if not self._persisted:
            return False
        engine = engine or get_engine()
        pk_name = self._primary_key_name
        pk_val = self._pk_for_where()

        if HAS_RUST_COMPILER:
            sql = _COMPILER.compile_delete(self.__tablename__, pk_name, engine.dialect)
        else:
            sql = f"DELETE FROM {self.__tablename__} WHERE {pk_name} = ?"

        await engine.execute(sql, (pk_val,))
        # A later save() inserts the row again.
        self._persisted = False
        return True

    # ------------------------------------------------------------------
    # Unit of Work support
    # ------------------------------------------------------------------
    def _memento(self) -> Tuple[bool, Dict[str, Any], Any]:
        return (self._persisted, self._state.get_snapshot_dict(), self._state.get_field(self._primary_key_name))

    def _restore(self, memento: Tuple[bool, Dict[str, Any], Any]) -> None:
        persisted, snapshot, pk_val = memento
        self._persisted = persisted
        self._state.set_field(self._primary_key_name, pk_val)
        self._state.restore_snapshot(snapshot)

    def __repr__(self) -> str:
        pk_val = getattr(self, self._primary_key_name, None)
        return f"<{self.__class__.__name__} id={pk_val}>"
