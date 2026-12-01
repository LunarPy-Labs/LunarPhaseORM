import copy
import json
from datetime import date, datetime
from typing import Any, Optional

from lunarphase.core.ast import ASTNode, ColumnRef, Comparable, JSONPath

# Defaults of these types are deep-copied per instance so instances never share
# (and silently mutate) the same container.
_MUTABLE_DEFAULT_TYPES = (dict, list, set, bytearray)


class FieldDescriptor(Comparable):
    """A model column. Comparison operators build query conditions
    (``User.age > 18``); see ``lunarphase.core.ast.Comparable``.

    Field values live in the instance ``__dict__``. This is a non-data
    descriptor (no ``__set__``), so reading and writing ``user.age`` is plain
    attribute access; ``__get__`` only runs on the class (returning the field
    for query building) or when the value was not loaded.
    """

    #: Values of this field are immutable (int, str, ...), so a snapshot can
    #: hold a reference instead of a deep copy.
    _snapshot_by_ref = False

    def __init__(
        self,
        name: Optional[str] = None,
        primary_key: bool = False,
        nullable: bool = True,
        default: Any = None,
        data_type: str = "TEXT",
    ):
        self.name = name
        self.primary_key = primary_key
        self.nullable = nullable
        self.default = default
        self.data_type = data_type
        self.auto_increment = False
        self.owner_class: Optional[type] = None

    def __set_name__(self, owner, name: str):
        if not self.name:
            self.name = name
        self.owner_class = owner

    def __get__(self, instance, owner):
        if instance is None:
            return self
        return None  # not loaded (e.g. excluded by select()); loaded values live in __dict__

    # ------------------------------------------------------------------
    # Value handling
    # ------------------------------------------------------------------
    def get_default(self) -> Any:
        """Default for a new instance: callables are called, containers copied."""
        default = self.default
        if callable(default):
            return default()
        if isinstance(default, _MUTABLE_DEFAULT_TYPES):
            return copy.deepcopy(default)
        return default

    def to_db(self, value: Any, dialect: str = "sqlite") -> Any:
        """Convert a Python value into a driver parameter."""
        return value

    def from_db(self, value: Any) -> Any:
        """Convert a value read from the driver into a Python value."""
        return value

    def db_type(self, dialect: str = "sqlite") -> str:
        """Column type used in generated DDL for ``dialect``."""
        return self.data_type

    # Query expressions
    def _col_ref(self) -> ColumnRef:
        table_name = getattr(self.owner_class, "__tablename__", None) if self.owner_class else None
        return ColumnRef(self.name or "", table_name, field=self)

    def _operand(self) -> ASTNode:
        return self._col_ref()


class PrimaryKeyField(FieldDescriptor):
    _snapshot_by_ref = True

    def __init__(self, name: Optional[str] = None, auto_increment: bool = True):
        super().__init__(name=name, primary_key=True, nullable=False, data_type="INTEGER")
        self.auto_increment = auto_increment


class IntegerField(FieldDescriptor):
    _snapshot_by_ref = True

    def __init__(self, name: Optional[str] = None, primary_key: bool = False, nullable: bool = True, default: Any = None):
        super().__init__(name=name, primary_key=primary_key, nullable=nullable, default=default, data_type="INTEGER")


class StringField(FieldDescriptor):
    _snapshot_by_ref = True

    def __init__(self, name: Optional[str] = None, primary_key: bool = False, nullable: bool = True, default: Any = None):
        super().__init__(name=name, primary_key=primary_key, nullable=nullable, default=default, data_type="VARCHAR(255)")


class FloatField(FieldDescriptor):
    _snapshot_by_ref = True

    def __init__(self, name: Optional[str] = None, primary_key: bool = False, nullable: bool = True, default: Any = None):
        super().__init__(name=name, primary_key=primary_key, nullable=nullable, default=default, data_type="REAL")

    def db_type(self, dialect: str = "sqlite") -> str:
        # Postgres REAL is a 4-byte float; DOUBLE PRECISION matches Python floats.
        return "DOUBLE PRECISION" if dialect == "postgres" else self.data_type


class BooleanField(FieldDescriptor):
    _snapshot_by_ref = True

    def __init__(self, name: Optional[str] = None, primary_key: bool = False, nullable: bool = True, default: Any = None):
        super().__init__(name=name, primary_key=primary_key, nullable=nullable, default=default, data_type="BOOLEAN")

    def from_db(self, value: Any) -> Any:
        # SQLite and MySQL return 0/1 integers for BOOLEAN columns.
        if isinstance(value, int) and not isinstance(value, bool):
            return bool(value)
        return value


class DateTimeField(FieldDescriptor):
    _snapshot_by_ref = True

    def __init__(self, name: Optional[str] = None, primary_key: bool = False, nullable: bool = True, default: Any = None):
        super().__init__(name=name, primary_key=primary_key, nullable=nullable, default=default, data_type="DATETIME")

    def to_db(self, value: Any, dialect: str = "sqlite") -> Any:
        # SQLite has no datetime type; store ISO-8601 text in the same layout as
        # CURRENT_TIMESTAMP so string comparisons stay ordered. asyncpg and
        # aiomysql take datetime objects directly.
        if dialect == "sqlite" and isinstance(value, (datetime, date)):
            if isinstance(value, datetime):
                return value.isoformat(sep=" ")
            return value.isoformat()
        return value

    def from_db(self, value: Any) -> Any:
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value)
            except ValueError:
                return value
        return value

    def db_type(self, dialect: str = "sqlite") -> str:
        return "TIMESTAMP" if dialect == "postgres" else self.data_type


class JSONField(FieldDescriptor):
    def __init__(self, name: Optional[str] = None, nullable: bool = True, default: Any = None):
        super().__init__(name=name, primary_key=False, nullable=nullable, default=default, data_type="JSON")

    def __getitem__(self, key: Any) -> JSONPath:
        """Path into the JSON value for queries: ``Product.attrs["dims"]["w"] > 10``."""
        return JSONPath(self)[key]

    def db_type(self, dialect: str = "sqlite") -> str:
        # PostgreSQL's `json` type has no equality operator, so UNION,
        # INTERSECT, EXCEPT, DISTINCT and GROUP BY fail on tables using it;
        # `jsonb` supports them (and indexing).
        return "JSONB" if dialect == "postgres" else self.data_type

    def to_db(self, value: Any, dialect: str = "sqlite") -> Any:
        if value is None:
            return None
        return json.dumps(value)

    def from_db(self, value: Any) -> Any:
        if isinstance(value, (bytes, bytearray)):
            value = value.decode()
        if isinstance(value, str):
            try:
                return json.loads(value)
            except ValueError:
                return value
        return value


#: ``on_delete`` actions accepted by ForeignKeyField (same meaning on SQLite,
#: PostgreSQL and MySQL; SET DEFAULT is left out because InnoDB rejects it).
ON_DELETE_ACTIONS = ("CASCADE", "SET NULL", "RESTRICT", "NO ACTION")


class ForeignKeyField(FieldDescriptor):
    """A column holding another model's primary key, backed by a FOREIGN KEY constraint.

    ::

        class Post(Model):
            author_id = ForeignKeyField(lambda: Author, on_delete="CASCADE", nullable=False)

    Migrations create the constraint, so the database rejects rows pointing
    at a missing parent and applies ``on_delete`` when the parent is deleted:

    * ``"RESTRICT"`` (default): deleting a referenced parent fails;
    * ``"CASCADE"``: the child rows are deleted too;
    * ``"SET NULL"``: the column is set to NULL (needs ``nullable=True``);
    * ``"NO ACTION"``: like RESTRICT, checked at the end of the statement.

    The column type follows the target's primary key. ``target`` is a model
    class or a callable returning one (for models defined later). Relations
    (``BelongsTo`` / ``HasMany`` / ``HasOne``) find this column automatically
    when ``foreign_key=`` is omitted.
    """

    _snapshot_by_ref = True

    def __init__(
        self,
        target: Any,
        *,
        on_delete: str = "RESTRICT",
        nullable: bool = True,
        default: Any = None,
        name: Optional[str] = None,
    ):
        action = " ".join(on_delete.upper().replace("_", " ").split()) if isinstance(on_delete, str) else None
        if action not in ON_DELETE_ACTIONS:
            raise ValueError(f"on_delete must be one of {', '.join(ON_DELETE_ACTIONS)}, got {on_delete!r}")
        if action == "SET NULL" and not nullable:
            raise ValueError("on_delete='SET NULL' needs nullable=True")
        super().__init__(name=name, primary_key=False, nullable=nullable, default=default, data_type="INTEGER")
        self._target = target
        self.on_delete = action

    @property
    def target_model(self) -> Any:
        target = self._target
        if not isinstance(target, type) and callable(target):
            target = target()
        if not isinstance(getattr(target, "_fields", None), dict):
            raise TypeError(f"ForeignKeyField target must be a model class, got {target!r}")
        return target

    @property
    def target_field(self) -> FieldDescriptor:
        """The referenced primary key field."""
        target = self.target_model
        return target._fields[target._primary_key_name]

    @property
    def target_table(self) -> str:
        return self.target_model.__tablename__

    @property
    def target_column(self) -> str:
        return self.target_model._primary_key_name

    def db_type(self, dialect: str = "sqlite") -> str:
        # Same type as the referenced key (INTEGER for PrimaryKeyField, whose
        # SERIAL / AUTO_INCREMENT forms are integers too).
        return self.target_field.db_type(dialect)
