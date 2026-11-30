from __future__ import annotations

import json
import math
import operator
import re
from typing import TYPE_CHECKING, Any, Dict, Generic, List, Optional, Tuple, Type, TypeVar, Union

from lunarphase._rust import rust_attr
from lunarphase.core.ast import (
    Aggregate,
    Comparable,
    Arithmetic,
    ASTNode,
    BinaryOp,
    BooleanOp,
    ColumnRef,
    Condition,
    JSONPath,
    Literal,
    NotOp,
    Raw,
    Subquery,
    as_operand,
)
from lunarphase.core.fields import FieldDescriptor
from lunarphase.core.relations import attach_siblings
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
_OPERATORS = {
    "=", "!=", "<>", "<", "<=", ">", ">=", "IN", "NOT IN", "LIKE", "NOT LIKE", "IS", "IS NOT", "BETWEEN",
}
_JOIN_TYPES = {"INNER", "LEFT", "LEFT OUTER", "RIGHT", "RIGHT OUTER", "FULL", "FULL OUTER", "CROSS"}
# Largest LIMIT each dialect accepts, used when only OFFSET is given.
_NO_LIMIT = {"sqlite": "-1", "mysql": "18446744073709551615"}

SelectItem = Union[str, Aggregate, JSONPath]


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


def _rowcount(result: Any) -> int:
    """Affected rows from engine.execute(): an int (SQLite, MySQL) or a
    Postgres status string such as 'UPDATE 3'."""
    if isinstance(result, int):
        return result
    if isinstance(result, str) and result.split() and result.split()[-1].isdigit():
        return int(result.split()[-1])
    return 0


class _Ctx:
    """Compilation state: target dialect, bound parameters (in text order) and
    the names of CTEs already defined by an enclosing WITH."""

    __slots__ = ("dialect", "params", "cte_scope")

    def __init__(self, dialect: str):
        self.dialect = dialect
        self.params: List[Any] = []
        self.cte_scope: set = set()


def _sql_with(ctes: List["CTE"], ctx: _Ctx) -> str:
    """``WITH [RECURSIVE] a AS (...), b AS (...) `` for CTEs not already in scope."""
    pending = [c for c in ctes if c.name not in ctx.cte_scope]
    if not pending:
        return ""
    # In scope before compiling the bodies: recursive references must not
    # define the CTE again.
    ctx.cte_scope.update(c.name for c in pending)
    recursive = any(c.recursive for c in pending)
    parts = [f"{c.name} AS ({c.query._sql_select(ctx)})" for c in pending]
    return f"WITH {'RECURSIVE ' if recursive else ''}{', '.join(parts)} "


class QueryBuilder(Generic[T]):
    """Fluent SELECT builder.

    Builders are immutable: every chained call returns a new builder, so a
    base query can be reused safely (``q.first()`` does not change ``q``).
    """

    def __init__(self, model_cls: Type[T]):
        self.model_cls = model_cls
        self.table_name = getattr(model_cls, "__tablename__", model_cls.__name__.lower())
        self._columns: List[SelectItem] = []
        self._distinct = False
        self._where: Optional[Condition] = None
        self._joins: List[Tuple[str, str, Union[str, Condition]]] = []  # (join_type, table, on)
        self._group_bys: List[SelectItem] = []
        self._having: Optional[Condition] = None
        self._order_bys: List[Tuple[SelectItem, str]] = []  # (col, dir)
        self._limit: Optional[int] = None
        self._offset: Optional[int] = None
        self._with_relations: List[str] = []
        self._sibling_loading = True
        self._ctes: List["CTE"] = []
        self._from_cte: Optional["CTE"] = None

    def _clone(self) -> "QueryBuilder[T]":
        clone = self.__class__.__new__(self.__class__)
        clone.__dict__.update(self.__dict__)
        clone._columns = list(self._columns)
        clone._joins = list(self._joins)
        clone._group_bys = list(self._group_bys)
        clone._order_bys = list(self._order_bys)
        clone._with_relations = list(self._with_relations)
        clone._ctes = list(self._ctes)
        return clone

    # ------------------------------------------------------------------
    # Building
    # ------------------------------------------------------------------
    def select(self, *fields: Any) -> "QueryBuilder[T]":
        """Columns (names or fields), aggregates (``Sum(Order.total)``) and JSON
        paths (``Product.attrs["color"]``) to select."""
        q = self._clone()
        for item in fields:
            if isinstance(item, (Aggregate, JSONPath)):
                self._dry_compile(lambda ctx: q._sql_select_item(item, ctx))
                q._columns.append(item)
            else:
                q._columns.append(_column_sql(item, _SELECT_RE))
        return q

    def distinct(self, enabled: bool = True) -> "QueryBuilder[T]":
        q = self._clone()
        q._distinct = bool(enabled)
        return q

    def _conditions(self, conditions: Tuple[Any, ...], kwargs: Dict[str, Any]) -> Optional[Condition]:
        conds: List[Condition] = []
        for cond in conditions:
            if not isinstance(cond, Condition):
                raise TypeError(
                    f"Expected a condition such as User.age > 18, got {cond!r}"
                )
            conds.append(cond)
        model_fields = getattr(self.model_cls, "_fields", {})
        for key, val in kwargs.items():
            op = "="
            if key.endswith("__in"):
                key, op = key[:-4], "IN"
                val = list(val) if not isinstance(val, (str, bytes)) and hasattr(val, "__iter__") else val
            _check_name(key, _BARE_NAME_RE, "column name")
            conds.append(BinaryOp(ColumnRef(key, self.table_name, model_fields.get(key)), op, Literal(val)))
        if not conds:
            return None
        combined = conds[0] if len(conds) == 1 else BooleanOp("AND", conds)
        # Validate now (column names, operators, values) so mistakes surface at
        # the call site rather than when the query runs.
        self._dry_compile(lambda ctx: self._sql_condition(combined, ctx))
        return combined

    def where(self, *conditions: Any, **kwargs: Any) -> "QueryBuilder[T]":
        """Add conditions, ANDed with the existing ones.

        Accepts expressions (``User.age > 18``, ``(a) | (b)``, ``~cond``,
        ``Raw(...)``) and ``column=value`` / ``column__in=[...]`` keywords.
        """
        new = self._conditions(conditions, kwargs)
        q = self._clone()
        if new is not None:
            q._where = new if q._where is None else BooleanOp("AND", [q._where, new])
        return q

    def or_where(self, *conditions: Any, **kwargs: Any) -> "QueryBuilder[T]":
        """``(existing conditions) OR (new conditions)``; the new ones are ANDed together."""
        new = self._conditions(conditions, kwargs)
        q = self._clone()
        if new is not None:
            q._where = new if q._where is None else BooleanOp("OR", [q._where, new])
        return q

    def group_by(self, *fields: Any) -> "QueryBuilder[T]":
        q = self._clone()
        for item in fields:
            if isinstance(item, JSONPath):
                self._dry_compile(lambda ctx: q._json_value(item, ctx))
                q._group_bys.append(item)
            else:
                q._group_bys.append(_column_sql(item))
        return q

    def having(self, *conditions: Any, **kwargs: Any) -> "QueryBuilder[T]":
        """Filter groups, e.g. ``.having(Sum(Order.total) > 100)``."""
        new = self._conditions(conditions, kwargs)
        q = self._clone()
        if new is not None:
            q._having = new if q._having is None else BooleanOp("AND", [q._having, new])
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
        if isinstance(field, (Aggregate, JSONPath)):
            self._dry_compile(lambda ctx: q._sql_order_item(field, ctx))
            q._order_bys.append((field, direction_sql))
        else:
            q._order_bys.append((_column_sql(field), direction_sql))
        return q

    def join(self, target_model: Type[Any], on: Any, join_type: str = "INNER") -> "QueryBuilder[T]":
        """Join another model's table.

        ``on`` is a condition (``Post.author_id == Author.id``) or a raw SQL
        string; raw strings are inserted verbatim, never build them from user input.
        """
        join_sql = " ".join(join_type.upper().split()) if isinstance(join_type, str) else None
        if join_sql not in _JOIN_TYPES:
            raise ValueError(f"Unsupported join type: {join_type!r}")
        if isinstance(on, Condition):
            self._dry_compile(lambda ctx: self._sql_condition(on, ctx))
        elif not isinstance(on, str):
            raise TypeError(f"join() 'on' must be a condition or an SQL string, got {on!r}")
        q = self._clone()
        if isinstance(target_model, CTE):
            q._register_cte(target_model)
            target_table = target_model.name
        else:
            target_table = getattr(target_model, "__tablename__", target_model.__name__.lower())
        q._joins.append((join_sql, target_table, on))
        return q

    # Set operations and CTEs ------------------------------------------
    def union(self, *others: Any) -> "CompoundQuery[T]":
        """``self UNION other ...`` (duplicates removed); see CompoundQuery."""
        return CompoundQuery(self, []).union(*others)

    def union_all(self, *others: Any) -> "CompoundQuery[T]":
        return CompoundQuery(self, []).union_all(*others)

    def intersect(self, *others: Any) -> "CompoundQuery[T]":
        return CompoundQuery(self, []).intersect(*others)

    def except_(self, *others: Any) -> "CompoundQuery[T]":
        return CompoundQuery(self, []).except_(*others)

    def cte(self, name: str, recursive: bool = False) -> "CTE":
        """Turn this query into a named common table expression (``WITH name AS (...)``)."""
        return CTE(name, self, recursive)

    def _register_cte(self, cte: "CTE") -> None:
        if not isinstance(cte, CTE):
            raise TypeError(f"Expected a CTE (query.cte('name')), got {cte!r}")
        for existing in self._ctes:
            if existing.name == cte.name:
                if existing.query is not cte.query:
                    raise ValueError(f"Two different CTEs named {cte.name!r} in one query")
                return
        self._ctes.append(cte)

    def with_cte(self, *ctes: "CTE") -> "QueryBuilder[T]":
        """Define CTEs for this query (``from_cte()`` and ``join(cte)`` add them automatically)."""
        q = self._clone()
        for cte in ctes:
            q._register_cte(cte)
        return q

    def from_cte(self, cte: "CTE") -> "QueryBuilder[T]":
        """Read rows from a CTE instead of the model's table.

        The CTE is aliased as the model's table, so model fields keep working
        in conditions and the rows hydrate as model instances.
        """
        q = self._clone()
        q._register_cte(cte)
        q._from_cte = cte
        return q

    def _needs_wrap(self, ctx: _Ctx) -> bool:
        """Whether this query must be wrapped as a subquery inside a compound query."""
        return bool(
            self._order_bys or self._limit is not None or self._offset is not None
            or any(c.name not in ctx.cte_scope for c in self._ctes)
        )

    def sibling_loading(self, enabled: bool = True) -> "QueryBuilder[T]":
        """Turn sibling loading on/off for this query's results.

        When on (the default), accessing a relation on one returned instance
        loads it for all of them in one query and caches it on each. Turn it
        off for large result sets where only a few relations are accessed.
        """
        q = self._clone()
        q._sibling_loading = bool(enabled)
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
    @staticmethod
    def _dry_compile(compile_fn) -> None:
        compile_fn(_Ctx("sqlite"))

    def _sql_aggregate(self, agg: Aggregate, ctx: _Ctx) -> str:
        if agg.column is None:
            inner = "*"
        elif isinstance(agg.column, JSONPath):
            if agg.func != "COUNT" and ctx.dialect == "postgres":
                # jsonb has no SUM/AVG/MIN/MAX: aggregate the numeric value.
                inner = f"({self._json_text(agg.column, ctx)})::numeric"
            else:
                inner = self._json_value(agg.column, ctx)
        elif isinstance(agg.column, FieldDescriptor):
            inner = agg.column._col_ref().full_name()
        elif isinstance(agg.column, str):
            inner = _check_name(agg.column, _COLUMN_RE, "column name")
        else:
            raise TypeError(f"Aggregate column must be a field or column name, got {agg.column!r}")
        return f"{agg.func}({'DISTINCT ' if agg.distinct else ''}{inner})"

    def _sql_operand(self, node: ASTNode, ctx: _Ctx, field: Optional[FieldDescriptor] = None) -> str:
        if isinstance(node, ColumnRef):
            return _check_name(node.full_name(), _COLUMN_RE, "column name")
        if isinstance(node, Literal):
            ctx.params.append(field.to_db(node.value, ctx.dialect) if field is not None else node.value)
            return "?"
        if isinstance(node, Aggregate):
            return self._sql_aggregate(node, ctx)
        if isinstance(node, JSONPath):
            return self._json_value(node, ctx)
        if isinstance(node, Arithmetic):
            left = self._sql_operand(node.left, ctx)
            right = self._sql_operand(node.right, ctx)
            return f"({left} {node.op} {right})"
        if isinstance(node, Subquery):
            return f"({node.query._sql_select(ctx)})"
        raise TypeError(f"Unsupported expression: {node!r}")

    def _sql_condition(self, node: Condition, ctx: _Ctx, nested: bool = False) -> str:
        if isinstance(node, BooleanOp):
            sql = f" {node.op} ".join(self._sql_condition(c, ctx, nested=True) for c in node.conditions)
            return f"({sql})" if nested and len(node.conditions) > 1 else sql
        if isinstance(node, NotOp):
            return f"NOT ({self._sql_condition(node.condition, ctx)})"
        if isinstance(node, Raw):
            ctx.params.extend(node.params)
            return f"({node.sql})"
        if isinstance(node, BinaryOp):
            return self._sql_comparison(node, ctx)
        raise TypeError(f"Unsupported condition: {node!r}")

    def _sql_comparison(self, node: BinaryOp, ctx: _Ctx) -> str:
        op = node.op.upper() if isinstance(node.op, str) else node.op
        if op not in _OPERATORS:
            raise ValueError(f"Unsupported operator: {node.op!r}")
        if isinstance(node.left, JSONPath):
            return self._sql_json_comparison(node.left, op, node.right, ctx)
        field = node.left.field if isinstance(node.left, ColumnRef) else None
        convert = field if op not in ("LIKE", "NOT LIKE") else None
        left = self._sql_operand(node.left, ctx)
        right = node.right

        if isinstance(right, Literal) and right.value is None:
            if op in ("=", "IS"):
                return f"{left} IS NULL"
            if op in ("!=", "<>", "IS NOT"):
                return f"{left} IS NOT NULL"

        if op in ("IN", "NOT IN"):
            if isinstance(right, Subquery):
                return f"{left} {op} {self._sql_operand(right, ctx)}"
            values = right.value if isinstance(right, Literal) else None
            if isinstance(values, (str, bytes)) or not isinstance(values, (list, tuple, set, frozenset)):
                raise TypeError(f"{op} expects a list of values or a subquery for {left}, got {values!r}")
            if not values:
                # "x IN ()" is a syntax error on Postgres/MySQL.
                return "1 = 0" if op == "IN" else "1 = 1"
            placeholders = ", ".join(self._sql_operand(Literal(v), ctx, convert) for v in values)
            return f"{left} {op} ({placeholders})"

        if op == "BETWEEN":
            low, high = right.value
            low_sql = self._sql_operand(Literal(low), ctx, convert)
            high_sql = self._sql_operand(Literal(high), ctx, convert)
            return f"{left} BETWEEN {low_sql} AND {high_sql}"

        right_sql = self._sql_operand(right, ctx, convert if isinstance(right, Literal) else None)
        return f"{left} {op} {right_sql}"

    # JSON paths ---------------------------------------------------------
    @staticmethod
    def _json_column(node: JSONPath) -> str:
        return _check_name(node.field._col_ref().full_name(), _COLUMN_RE, "column name")

    def _json_value(self, node: JSONPath, ctx: _Ctx) -> str:
        """The JSON value at the path, comparable and orderable by JSON type."""
        node._operand()  # rejects an empty path
        col = self._json_column(node)
        if ctx.dialect == "postgres":
            return f"({col}::jsonb #> '{node.pg_path()}')"
        if ctx.dialect == "mysql":
            return f"JSON_EXTRACT({col}, '{node.json_path()}')"
        return f"json_extract({col}, '{node.json_path()}')"

    def _json_text(self, node: JSONPath, ctx: _Ctx) -> str:
        """The value as unquoted text (for LIKE)."""
        col = self._json_column(node)
        if ctx.dialect == "postgres":
            return f"({col} #>> '{node.pg_path()}')"
        if ctx.dialect == "mysql":
            return f"JSON_UNQUOTE(JSON_EXTRACT({col}, '{node.json_path()}'))"
        return f"json_extract({col}, '{node.json_path()}')"

    def _json_select(self, node: JSONPath, ctx: _Ctx) -> str:
        """The value as JSON text; values() decodes it into Python objects."""
        if ctx.dialect in ("postgres", "mysql"):
            return self._json_value(node, ctx)  # drivers return JSON values as text
        col, path = self._json_column(node), node.json_path()
        extract = f"json_extract({col}, '{path}')"
        return (
            f"CASE json_type({col}, '{path}') WHEN 'object' THEN {extract} WHEN 'array' THEN {extract} "
            f"WHEN 'true' THEN 'true' WHEN 'false' THEN 'false' ELSE json_quote({extract}) END"
        )

    def _json_literal(self, value: Any, ctx: _Ctx) -> str:
        if ctx.dialect == "postgres":
            ctx.params.append(json.dumps(value))
            return "CAST(? AS jsonb)"
        if ctx.dialect == "mysql":
            ctx.params.append(json.dumps(value))
            return "CAST(? AS JSON)"
        # SQLite's json_extract returns plain SQL values (true -> 1).
        if isinstance(value, (str, int, float, bool)):
            ctx.params.append(value)
        else:
            ctx.params.append(json.dumps(value, separators=(",", ":")))
        return "?"

    @staticmethod
    def _json_null_check(value_sql: str, ctx: _Ctx, negate: bool) -> str:
        # SQLite returns NULL for both a missing key and JSON null; the others
        # return SQL NULL for a missing key and a JSON null value otherwise.
        if ctx.dialect not in ("postgres", "mysql"):
            return f"{value_sql} IS {'NOT ' if negate else ''}NULL"
        null = "'null'::jsonb" if ctx.dialect == "postgres" else "CAST('null' AS JSON)"
        if negate:
            return f"({value_sql} IS NOT NULL AND {value_sql} <> {null})"
        return f"({value_sql} IS NULL OR {value_sql} = {null})"

    def _sql_json_comparison(self, path: JSONPath, op: str, right: ASTNode, ctx: _Ctx) -> str:
        if op in ("LIKE", "NOT LIKE"):
            return f"{self._json_text(path, ctx)} {op} {self._sql_operand(right, ctx)}"
        value = self._json_value(path, ctx)
        if isinstance(right, Literal) and right.value is None:
            if op in ("=", "IS"):
                return self._json_null_check(value, ctx, negate=False)
            if op in ("!=", "<>", "IS NOT"):
                return self._json_null_check(value, ctx, negate=True)
        if op in ("IN", "NOT IN"):
            if isinstance(right, Subquery):
                return f"{value} {op} {self._sql_operand(right, ctx)}"
            values = right.value if isinstance(right, Literal) else None
            if isinstance(values, (str, bytes)) or not isinstance(values, (list, tuple, set, frozenset)):
                raise TypeError(f"{op} expects a list of values, got {values!r}")
            if not values:
                return "1 = 0" if op == "IN" else "1 = 1"
            # MySQL does not support IN with JSON values; equalities work everywhere.
            matches = " OR ".join(f"{value} = {self._json_literal(v, ctx)}" for v in values)
            return f"({matches})" if op == "IN" else f"NOT ({matches})"
        if op == "BETWEEN":
            low, high = right.value
            return f"({value} >= {self._json_literal(low, ctx)} AND {value} <= {self._json_literal(high, ctx)})"
        if isinstance(right, Literal):
            return f"{value} {op} {self._json_literal(right.value, ctx)}"
        return f"{value} {op} {self._sql_operand(right, ctx)}"

    # Clause items -----------------------------------------------------
    def _sql_select_item(self, item: SelectItem, ctx: _Ctx) -> str:
        if isinstance(item, Aggregate):
            return f"{self._sql_aggregate(item, ctx)} AS {item.alias_name}"
        if isinstance(item, JSONPath):
            return f"{self._json_select(item, ctx)} AS {item.alias_name}"
        return item

    def _sql_order_item(self, item: SelectItem, ctx: _Ctx) -> str:
        if isinstance(item, Aggregate):
            return self._sql_aggregate(item, ctx)
        if isinstance(item, JSONPath):
            return self._json_value(item, ctx)
        return item

    def _sql_select(self, ctx: _Ctx) -> str:
        """The full SELECT statement; parameters are appended to ``ctx`` in text order."""
        with_sql = _sql_with(self._ctes, ctx)
        columns = [self._sql_select_item(c, ctx) for c in self._columns]
        if columns:
            cols_str = ", ".join(columns)
        else:
            # With joins, only the model's own columns are hydrated.
            cols_str = f"{self.table_name}.*" if self._joins else "*"
        from_sql = f"{self._from_cte.name} AS {self.table_name}" if self._from_cte else self.table_name
        sql = f"{with_sql}SELECT {'DISTINCT ' if self._distinct else ''}{cols_str} FROM {from_sql}"

        for jtype, jtable, on in self._joins:
            on_sql = on if isinstance(on, str) else self._sql_condition(on, ctx)
            sql += f" {jtype} JOIN {jtable} ON {on_sql}"
        if self._where is not None:
            sql += " WHERE " + self._sql_condition(self._where, ctx)
        if self._group_bys:
            sql += " GROUP BY " + ", ".join(self._sql_order_item(g, ctx) for g in self._group_bys)
        if self._having is not None:
            sql += " HAVING " + self._sql_condition(self._having, ctx)
        if self._order_bys:
            parts = [f"{self._sql_order_item(col, ctx)} {d}" for col, d in self._order_bys]
            sql += " ORDER BY " + ", ".join(parts)

        if self._limit is not None:
            sql += f" LIMIT {self._limit}"
        elif self._offset is not None and ctx.dialect in _NO_LIMIT:
            sql += f" LIMIT {_NO_LIMIT[ctx.dialect]}"  # OFFSET requires LIMIT there
        if self._offset is not None:
            sql += f" OFFSET {self._offset}"
        return sql

    def _compile_sql(self) -> Tuple[str, List[Any]]:
        ctx = _Ctx(get_engine().dialect)
        sql = self._sql_select(ctx)
        return sql, ctx.params

    def _unordered(self) -> "QueryBuilder[T]":
        q = self._clone()
        q._order_bys = []
        q._limit = q._offset = None
        return q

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

        if self._sibling_loading:
            attach_siblings(instances, dedupe=uow is not None)
        for rel_name in self._with_relations:
            await getattr(self.model_cls, rel_name).eager_load(instances)

        return instances

    async def first(self) -> Optional[T]:
        results = await self.limit(1).all()
        return results[0] if results else None

    async def values(self, *fields: Any) -> List[Dict[str, Any]]:
        """Run the query and return plain dicts instead of model instances.

        Use it for aggregates and grouped queries; ``fields`` is a shortcut for
        ``.select(*fields).values()``.
        """
        q = self.select(*fields) if fields else self
        sql, params = q._compile_sql()
        rows = await get_engine().fetch_all(sql, tuple(params))
        json_keys = [c.alias_name for c in q._columns if isinstance(c, JSONPath)]
        for row in rows:
            for key in json_keys:
                value = row.get(key)
                if isinstance(value, (bytes, bytearray)):
                    value = value.decode()
                if isinstance(value, str):
                    row[key] = json.loads(value)
        return rows

    async def count(self) -> int:
        engine = get_engine()
        ctx = _Ctx(engine.dialect)
        if self._group_bys or self._distinct:
            # Count result rows (groups / distinct rows), not table rows.
            inner = self._unordered()
            if inner._group_bys and not inner._columns:
                # "SELECT * ... GROUP BY x" is rejected by Postgres and by MySQL's
                # ONLY_FULL_GROUP_BY mode; the grouping columns identify each group.
                inner._columns = list(inner._group_bys)
            sql = f"SELECT COUNT(*) AS cnt FROM ({inner._sql_select(ctx)}) AS lunarphase_count"
        else:
            q = self._unordered()
            q._columns = [Aggregate("COUNT", alias="cnt")]
            sql = q._sql_select(ctx)
        row = await engine.fetch_one(sql, tuple(ctx.params))
        return int(list(row.values())[0]) if row else 0

    async def exists(self) -> bool:
        c = await self.count()
        return c > 0

    async def _aggregate_value(self, func: str, column: Any) -> Any:
        if self._group_bys:
            raise ValueError(f"{func.lower()}() returns one value; use .values() for grouped aggregates")
        q = self._unordered()
        q._columns = []
        q = q.select(Aggregate(func, column, alias="value"))
        sql, params = q._compile_sql()
        row = await get_engine().fetch_one(sql, tuple(params))
        return row["value"] if row else None

    async def sum(self, column: Any) -> Any:
        """``SUM(column)`` over the matching rows (``None`` when there are none)."""
        return await self._aggregate_value("SUM", column)

    async def avg(self, column: Any) -> Any:
        return await self._aggregate_value("AVG", column)

    async def min(self, column: Any) -> Any:
        return await self._aggregate_value("MIN", column)

    async def max(self, column: Any) -> Any:
        return await self._aggregate_value("MAX", column)

    async def paginate(self, page: int = 1, per_page: int = 15) -> Tuple[List[T], int, int]:
        per_page = _non_negative_int(per_page, "per_page")
        if per_page == 0:
            raise ValueError("per_page must be greater than 0")
        page = max(1, _non_negative_int(page, "page"))
        total = await self.count()
        pages = math.ceil(total / per_page)
        items = await self.limit(per_page).offset((page - 1) * per_page).all()
        return items, total, pages

    # ------------------------------------------------------------------
    # Bulk writes
    # ------------------------------------------------------------------
    def _ensure_plain(self, action: str) -> None:
        unsupported = [
            name for name, used in (
                ("join()", self._joins), ("group_by()", self._group_bys), ("having()", self._having is not None),
                ("order_by()", self._order_bys), ("limit()", self._limit is not None),
                ("offset()", self._offset is not None), ("distinct()", self._distinct),
                ("select()", self._columns), ("with_cte()/from_cte()", self._ctes),
            ) if used
        ]
        if unsupported:
            raise ValueError(f"{action}() cannot be combined with {', '.join(unsupported)}")

    async def update(self, **values: Any) -> int:
        """``UPDATE`` every matching row and return how many rows changed.

        Values may be plain values or expressions such as ``Post.views + 1``.
        Instances already loaded in memory are not refreshed.
        """
        if not values:
            raise ValueError("update() needs at least one column=value")
        self._ensure_plain("update")
        engine = get_engine()
        ctx = _Ctx(engine.dialect)
        model_fields = getattr(self.model_cls, "_fields", {})
        assignments = []
        for name, value in values.items():
            _check_name(name, _BARE_NAME_RE, "column name")
            field = model_fields.get(name)
            if field is None:
                raise ValueError(f"{self.model_cls.__name__} has no field {name!r}")
            assignments.append(f"{name} = {self._sql_operand(as_operand(value), ctx, field)}")
        sql = f"UPDATE {self.table_name} SET {', '.join(assignments)}"
        if self._where is not None:
            sql += " WHERE " + self._sql_condition(self._where, ctx)
        return _rowcount(await engine.execute(sql, tuple(ctx.params)))

    async def delete(self) -> int:
        """``DELETE`` every matching row and return how many rows were removed."""
        self._ensure_plain("delete")
        engine = get_engine()
        ctx = _Ctx(engine.dialect)
        sql = f"DELETE FROM {self.table_name}"
        if self._where is not None:
            sql += " WHERE " + self._sql_condition(self._where, ctx)
        return _rowcount(await engine.execute(sql, tuple(ctx.params)))


class CompoundQuery(Generic[T]):
    """``UNION`` / ``UNION ALL`` / ``INTERSECT`` / ``EXCEPT`` of queries.

    Operators apply strictly left to right on every database (SQLite gives
    them equal precedence, PostgreSQL and MySQL bind INTERSECT tighter), so
    a change of operator wraps the left side in a subquery. Members that have
    ORDER BY / LIMIT / OFFSET are wrapped too. ``order_by()`` here takes
    result column names. Rows hydrate as the first query's model.
    MySQL needs 8.0.31+ for INTERSECT and EXCEPT.
    """

    def __init__(self, first: Any, parts: List[Tuple[str, Any]]):
        self.model_cls = first.model_cls
        self.table_name = first.table_name
        self._first = first
        self._parts: List[Tuple[str, Any]] = list(parts)
        self._order_bys: List[Tuple[str, str]] = []
        self._limit: Optional[int] = None
        self._offset: Optional[int] = None
        self._sibling_loading = True

    def _clone(self) -> "CompoundQuery[T]":
        clone = self.__class__.__new__(self.__class__)
        clone.__dict__.update(self.__dict__)
        clone._parts = list(self._parts)
        clone._order_bys = list(self._order_bys)
        return clone

    def _add(self, op: str, others: Tuple[Any, ...]) -> "CompoundQuery[T]":
        if not others:
            raise ValueError(f"{op} needs at least one query")
        for other in others:
            if not isinstance(other, (QueryBuilder, CompoundQuery)):
                raise TypeError(f"{op} expects queries, got {other!r}")
        q = self._clone()
        q._parts.extend((op, other) for other in others)
        return q

    def union(self, *others: Any) -> "CompoundQuery[T]":
        return self._add("UNION", others)

    def union_all(self, *others: Any) -> "CompoundQuery[T]":
        return self._add("UNION ALL", others)

    def intersect(self, *others: Any) -> "CompoundQuery[T]":
        return self._add("INTERSECT", others)

    def except_(self, *others: Any) -> "CompoundQuery[T]":
        return self._add("EXCEPT", others)

    def order_by(self, field: Any, direction: str = "asc") -> "CompoundQuery[T]":
        direction_sql = direction.upper() if isinstance(direction, str) else None
        if direction_sql not in ("ASC", "DESC"):
            raise ValueError(f"order_by direction must be 'asc' or 'desc', got {direction!r}")
        name = field.name if isinstance(field, FieldDescriptor) else _check_name(field, _BARE_NAME_RE, "result column name")
        q = self._clone()
        q._order_bys.append((name, direction_sql))
        return q

    def limit(self, count: int) -> "CompoundQuery[T]":
        q = self._clone()
        q._limit = _non_negative_int(count, "limit")
        return q

    def offset(self, count: int) -> "CompoundQuery[T]":
        q = self._clone()
        q._offset = _non_negative_int(count, "offset")
        return q

    def sibling_loading(self, enabled: bool = True) -> "CompoundQuery[T]":
        q = self._clone()
        q._sibling_loading = bool(enabled)
        return q

    def cte(self, name: str, recursive: bool = False) -> "CTE":
        return CTE(name, self, recursive)

    def _needs_wrap(self, ctx: _Ctx) -> bool:
        return True  # a compound inside a compound must be a subquery (SQLite)

    def _member_sql(self, query: Any, ctx: _Ctx, index: int) -> str:
        sql = query._sql_select(ctx)
        if query._needs_wrap(ctx):
            return f"SELECT * FROM ({sql}) AS lunarphase_m{index}"
        return sql

    def _sql_select(self, ctx: _Ctx) -> str:
        sql = self._member_sql(self._first, ctx, 0)
        previous = None
        for index, (op, query) in enumerate(self._parts, 1):
            if previous is not None and op != previous:
                sql = f"SELECT * FROM ({sql}) AS lunarphase_c{index}"
            sql = f"{sql} {op} {self._member_sql(query, ctx, index)}"
            previous = op
        if self._order_bys:
            sql += " ORDER BY " + ", ".join(f"{col} {d}" for col, d in self._order_bys)
        if self._limit is not None:
            sql += f" LIMIT {self._limit}"
        elif self._offset is not None and ctx.dialect in _NO_LIMIT:
            sql += f" LIMIT {_NO_LIMIT[ctx.dialect]}"
        if self._offset is not None:
            sql += f" OFFSET {self._offset}"
        return sql

    def _compile_sql(self) -> Tuple[str, List[Any]]:
        ctx = _Ctx(get_engine().dialect)
        sql = self._sql_select(ctx)
        return sql, ctx.params

    async def all(self) -> List[T]:
        sql, params = self._compile_sql()
        rows = await get_engine().fetch_all(sql, tuple(params))
        uow = current_unit_of_work()
        if uow is None:
            instances = [self.model_cls.hydrate(row) for row in rows]
        else:
            instances = [uow._load(self.model_cls, row) for row in rows]
        if self._sibling_loading:
            attach_siblings(instances, dedupe=uow is not None)
        return instances

    async def first(self) -> Optional[T]:
        results = await self.limit(1).all()
        return results[0] if results else None

    async def values(self) -> List[Dict[str, Any]]:
        sql, params = self._compile_sql()
        return await get_engine().fetch_all(sql, tuple(params))

    async def count(self) -> int:
        engine = get_engine()
        ctx = _Ctx(engine.dialect)
        inner = self._clone()
        inner._order_bys = []
        inner._limit = inner._offset = None
        sql = f"SELECT COUNT(*) AS cnt FROM ({inner._sql_select(ctx)}) AS lunarphase_count"
        row = await engine.fetch_one(sql, tuple(ctx.params))
        return int(list(row.values())[0]) if row else 0


class CTEColumn(Comparable):
    """A column of a CTE, for conditions: ``tree.c.id``."""

    def __init__(self, name: str, cte_name: str):
        self.name = name
        self.cte_name = cte_name

    def _operand(self) -> ASTNode:
        return ColumnRef(self.name, self.cte_name)


class _CTEColumns:
    __slots__ = ("_cte_name",)

    def __init__(self, cte_name: str):
        self._cte_name = cte_name

    def __getattr__(self, name: str) -> CTEColumn:
        if name.startswith("__"):
            raise AttributeError(name)
        return CTEColumn(_check_name(name, _BARE_NAME_RE, "column name"), self._cte_name)


class CTE:
    """A named common table expression, created with ``query.cte("name")``.

    Use it with ``Model.query().from_cte(cte)``, ``.join(cte, on=...)`` or
    ``.with_cte(cte)``; refer to its columns as ``cte.c.column``. For a
    recursive CTE, create it with ``recursive=True`` and add the recursive
    part with ``.union_all(query_that_joins_the_cte)``.
    """

    def __init__(self, name: str, query: Any, recursive: bool = False):
        self.name = _check_name(name, _BARE_NAME_RE, "CTE name")
        if not isinstance(query, (QueryBuilder, CompoundQuery)):
            raise TypeError(f"A CTE is built from a query, got {query!r}")
        self.query = query
        self.recursive = bool(recursive)
        self.c = _CTEColumns(self.name)

    def union(self, *others: Any) -> "CTE":
        return CTE(self.name, self.query.union(*others), self.recursive)

    def union_all(self, *others: Any) -> "CTE":
        return CTE(self.name, self.query.union_all(*others), self.recursive)

    def select(self, *columns: Any) -> "_CTESelect":
        """``SELECT columns FROM cte``, usable as a subquery: ``User.id.in_(cte.select("user_id"))``."""
        return _CTESelect(self, columns)

    def __repr__(self) -> str:
        return f"<CTE {self.name}{' recursive' if self.recursive else ''}>"


class _CTESelect:
    def __init__(self, cte: CTE, columns: Tuple[Any, ...]):
        self.cte = cte
        self.model_cls = cte.query.model_cls
        self.columns = [
            c.name if isinstance(c, CTEColumn) else _check_name(c, _BARE_NAME_RE, "column name")
            for c in columns
        ]

    def _needs_wrap(self, ctx: _Ctx) -> bool:
        return True

    def _sql_select(self, ctx: _Ctx) -> str:
        with_sql = _sql_with([self.cte], ctx)
        return f"{with_sql}SELECT {', '.join(self.columns) or '*'} FROM {self.cte.name}"
