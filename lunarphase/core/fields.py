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
        self.owner_class = None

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
        return ColumnRef(self.name, table_name, field=self)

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
