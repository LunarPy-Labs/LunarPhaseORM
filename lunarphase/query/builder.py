from __future__ import annotations

import math
import operator
import re
from typing import TYPE_CHECKING, Any, Generic, List, Optional, Tuple, Type, TypeVar

from lunarphase._rust import rust_attr
from lunarphase.core.ast import BinaryOp, ColumnRef, Literal
from lunarphase.core.fields import FieldDescriptor
from lunarphase.core.uow import current_unit_of_work
from lunarphase.db.engine import get_engine

if TYPE_CHECKING:
    from lunarphase.core.model import Model  # noqa: F401

# Kept for API compatibility; SELECT compilation happens in Python because it
# needs typed parameters and dialect-specific NULL/IN handling.
RustQueryCompiler = rust_attr("QueryCompiler")
HAS_RUST_COMPILER = RustQueryCompiler is not None

T = TypeVar("T", bound="Model")

_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
_BARE_NAME_RE = re.compile(rf"^{_NAME}$")
# column, table.column or schema.table.column
_COLUMN_RE = re.compile(rf"^{_NAME}(?:\.{_NAME}){{0,2}}$")
# same, plus * and table.*
_SELECT_RE = re.compile(rf"^(?:{_NAME}\.){{0,2}}(?:{_NAME}|\*)$")
_OPERATORS = {"=", "!=", "<>", "<", "<=", ">", ">=", "IN", "NOT IN", "LIKE", "NOT LIKE", "IS", "IS NOT"}
_JOIN_TYPES = {"INNER", "LEFT", "LEFT OUTER", "RIGHT", "RIGHT OUTER", "FULL", "FULL OUTER", "CROSS"}
# Largest LIMIT each dialect accepts, used when only OFFSET is given.
_NO_LIMIT = {"sqlite": "-1", "mysql": "18446744073709551615"}


def _check_name(name: Any, pattern: "re.Pattern[str]", what: str) -> str:
    if not isinstance(name, str) or not pattern.match(name):
        raise ValueError(f"Invalid {what}: {name!r}")
    return name


def _column_sql(col: Any, pattern: "re.Pattern[str]" = _COLUMN_RE) -> str:
    if isinstance(col, FieldDescriptor):
        return col._col_ref().full_name()
    return _check_name(col, pattern, "column name")


def _non_negative_int(value: Any, what: str) -> int:
    if isinstance(value, bool):
        raise TypeError(f"{what} must be an integer, got {value!r}")
    try:
        number = operator.index(value)
    except TypeError:
        raise TypeError(f"{what} must be an integer, got {value!r}") from None
    if number < 0:
        raise ValueError(f"{what} must be >= 0, got {number}")
    return number


class QueryBuilder(Generic[T]):
    """Fluent SELECT builder.

    Builders are immutable: every chained call returns a new builder, so a
    base query can be reused safely (``q.first()`` does not change ``q``).
    """

    def __init__(self, model_cls: Type[T]):
        self.model_cls = model_cls
        self.table_name = getattr(model_cls, "__tablename__", model_cls.__name__.lower())
        self._columns: List[str] = []
        # (sql column, operator, value, field used for parameter conversion)
        self._wheres: List[Tuple[str, str, Any, Optional[FieldDescriptor]]] = []
        self._joins: List[Tuple[str, str, str]] = []  # (join_type, table, condition)
        self._order_bys: List[Tuple[str, str]] = []  # (col, dir)
        self._limit: Optional[int] = None
        self._offset: Optional[int] = None
        self._with_relations: List[str] = []

    def _clone(self) -> "QueryBuilder[T]":
        clone = self.__class__.__new__(self.__class__)
        clone.__dict__.update(self.__dict__)
        clone._columns = list(self._columns)
        clone._wheres = list(self._wheres)
        clone._joins = list(self._joins)
        clone._order_bys = list(self._order_bys)
        clone._with_relations = list(self._with_relations)
        return clone

    def select(self, *fields: Any) -> "QueryBuilder[T]":
        q = self._clone()
        q._columns.extend(_column_sql(f, _SELECT_RE) for f in fields)
        return q

    def where(self, *conditions: Any, **kwargs: Any) -> "QueryBuilder[T]":
        q = self._clone()
        for cond in conditions:
            if not isinstance(cond, BinaryOp) or not isinstance(cond.left, ColumnRef):
                raise TypeError(
                    f"where() expects expressions such as User.age > 18, got {cond!r}"
                )
            op = cond.op.upper()
            if op not in _OPERATORS:
                raise ValueError(f"Unsupported operator: {cond.op!r}")
            col = _check_name(cond.left.full_name(), _COLUMN_RE, "column name")
            val = cond.right.value if isinstance(cond.right, Literal) else cond.right
            q._wheres.append((col, op, val, cond.left.field))
        model_fields = getattr(q.model_cls, "_fields", {})
        for key, val in kwargs.items():
            op = "="
            if key.endswith("__in"):
                key, op = key[:-4], "IN"
            _check_name(key, _BARE_NAME_RE, "column name")
            q._wheres.append((f"{q.table_name}.{key}", op, val, model_fields.get(key)))
        return q

    def limit(self, count: int) -> "QueryBuilder[T]":
        q = self._clone()
        q._limit = _non_negative_int(count, "limit")
        return q

    def offset(self, count: int) -> "QueryBuilder[T]":
        q = self._clone()
        q._offset = _non_negative_int(count, "offset")
        return q

    def order_by(self, field: Any, direction: str = "asc") -> "QueryBuilder[T]":
        direction_sql = direction.upper() if isinstance(direction, str) else None
        if direction_sql not in ("ASC", "DESC"):
            raise ValueError(f"order_by direction must be 'asc' or 'desc', got {direction!r}")
        q = self._clone()
        q._order_bys.append((_column_sql(field), direction_sql))
        return q

    def join(self, target_model: Type[Any], on: str, join_type: str = "INNER") -> "QueryBuilder[T]":
        """Join another model's table.

        ``on`` is inserted verbatim as SQL; never build it from user input.
        """
        join_sql = " ".join(join_type.upper().split()) if isinstance(join_type, str) else None
        if join_sql not in _JOIN_TYPES:
            raise ValueError(f"Unsupported join type: {join_type!r}")
        target_table = getattr(target_model, "__tablename__", target_model.__name__.lower())
        q = self._clone()
        q._joins.append((join_sql, target_table, on))
        return q

    def with_relations(self, *relations: str) -> "QueryBuilder[T]":
        for name in relations:
            descriptor = getattr(self.model_cls, name, None)
            if not hasattr(descriptor, "eager_load"):
                raise ValueError(f"{self.model_cls.__name__} has no relation named {name!r}")
        q = self._clone()
        q._with_relations.extend(relations)
        return q

    # ------------------------------------------------------------------
    # Compilation
    # ------------------------------------------------------------------
    def _compile_where(self, dialect: str) -> Tuple[List[str], List[Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        for col, op, val, field in self._wheres:
            convert = field is not None and op not in ("LIKE", "NOT LIKE")

            def to_param(value: Any) -> Any:
                return field.to_db(value, dialect) if convert else value

            if val is None and op in ("=", "IS"):
                clauses.append(f"{col} IS NULL")
            elif val is None and op in ("!=", "<>", "IS NOT"):
                clauses.append(f"{col} IS NOT NULL")
            elif op in ("IN", "NOT IN"):
                if isinstance(val, (str, bytes)) or not hasattr(val, "__iter__"):
                    raise TypeError(f"{op} expects a list of values for {col}, got {val!r}")
                values = list(val)
                if not values:
                    # "x IN ()" is a syntax error on Postgres/MySQL.
                    clauses.append("1 = 0" if op == "IN" else "1 = 1")
                    continue
                clauses.append(f"{col} {op} ({', '.join(['?'] * len(values))})")
                params.extend(to_param(v) for v in values)
            else:
                clauses.append(f"{col} {op} ?")
                params.append(to_param(val))
        return clauses, params

    def _compile_from(self, dialect: str) -> Tuple[str, List[Any]]:
        sql = f" FROM {self.table_name}"
        for jtype, jtable, jcond in self._joins:
            sql += f" {jtype} JOIN {jtable} ON {jcond}"
        clauses, params = self._compile_where(dialect)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        return sql, params

    def _compile_sql(self) -> Tuple[str, List[Any]]:
        dialect = get_engine().dialect

        if self._columns:
            cols_str = ", ".join(self._columns)
        else:
            # With joins, only the model's own columns are hydrated.
            cols_str = f"{self.table_name}.*" if self._joins else "*"
        from_sql, params = self._compile_from(dialect)
        sql = f"SELECT {cols_str}{from_sql}"

        if self._order_bys:
            sql += " ORDER BY " + ", ".join(f"{col} {d}" for col, d in self._order_bys)

        if self._limit is not None:
            sql += f" LIMIT {self._limit}"
        elif self._offset is not None and dialect in _NO_LIMIT:
            sql += f" LIMIT {_NO_LIMIT[dialect]}"  # OFFSET requires LIMIT there
        if self._offset is not None:
            sql += f" OFFSET {self._offset}"

        return sql, params

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    async def all(self) -> List[T]:
        engine = get_engine()
        sql, params = self._compile_sql()
        rows = await engine.fetch_all(sql, tuple(params))

        uow = current_unit_of_work()
        if uow is None:
            instances = [self.model_cls.hydrate(row) for row in rows]
        else:
            # Inside `async with uow.begin()`: one instance per row (identity map).
            instances = [uow._load(self.model_cls, row) for row in rows]

        for rel_name in self._with_relations:
            await getattr(self.model_cls, rel_name).eager_load(instances)

        return instances

    async def first(self) -> Optional[T]:
        results = await self.limit(1).all()
        return results[0] if results else None

    async def count(self) -> int:
        engine = get_engine()
        from_sql, params = self._compile_from(engine.dialect)
        row = await engine.fetch_one(f"SELECT COUNT(*) AS cnt{from_sql}", tuple(params))
        if row:
            return list(row.values())[0]
        return 0

    async def exists(self) -> bool:
        c = await self.count()
        return c > 0

    async def paginate(self, page: int = 1, per_page: int = 15) -> Tuple[List[T], int, int]:
        per_page = _non_negative_int(per_page, "per_page")
        if per_page == 0:
            raise ValueError("per_page must be greater than 0")
        page = max(1, _non_negative_int(page, "page"))
        total = await self.count()
        pages = math.ceil(total / per_page)
        items = await self.limit(per_page).offset((page - 1) * per_page).all()
        return items, total, pages
