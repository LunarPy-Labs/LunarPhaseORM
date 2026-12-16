"""Query expression tree.

Columns (FieldDescriptor), aggregates and arithmetic expressions are
*Comparable*: comparing them builds a ``BinaryOp`` condition. Conditions are
combined with ``&`` (AND), ``|`` (OR) and ``~`` (NOT); Python's ``and`` /
``or`` / ``not`` cannot be overloaded, so using them on a condition raises.
"""
import copy
import re
from typing import Any, Iterable, List, Optional, Sequence, Tuple

_ALIAS_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ASTNode:
    """Base class for all Abstract Syntax Tree nodes."""
    pass


def _is_subquery(value: Any) -> bool:
    # Duck-typed to avoid importing QueryBuilder (which imports this module).
    return hasattr(value, "_sql_select")


def _as_list(values: Any) -> Any:
    """Materialize iterables passed to IN so they can be compiled more than once."""
    if isinstance(values, (str, bytes)) or not isinstance(values, Iterable):
        return values  # rejected with a clear error when compiled
    return list(values)


# LIKE operators. "LIKE" follows the database's own case rules; "ILIKE" is
# case-insensitive and "CSLIKE" case-sensitive on every database.
LIKE_OPERATORS = frozenset({"LIKE", "NOT LIKE", "ILIKE", "NOT ILIKE", "CSLIKE", "NOT CSLIKE"})


def _like_op(case_sensitive: Optional[bool], negate: bool) -> str:
    if case_sensitive is None:
        op = "LIKE"
    elif case_sensitive is True:
        op = "CSLIKE"
    elif case_sensitive is False:
        op = "ILIKE"
    else:
        raise TypeError(f"case_sensitive must be True, False or None, got {case_sensitive!r}")
    return f"NOT {op}" if negate else op


def as_operand(value: Any) -> ASTNode:
    """Turn a column, expression, subquery or plain value into an operand node."""
    if isinstance(value, Comparable):
        return value._operand()
    if isinstance(value, ASTNode):
        return value
    if _is_subquery(value):
        return Subquery(value)
    return Literal(value)


class Comparable:
    """Mixin giving SQL comparison and arithmetic operators to an operand."""

    def _operand(self) -> ASTNode:
        raise NotImplementedError

    def _compare(self, op: str, other: Any) -> "BinaryOp":
        return BinaryOp(self._operand(), op, as_operand(other))

    def __eq__(self, other: Any) -> "BinaryOp":  # type: ignore[override]
        if other is None:
            return BinaryOp(self._operand(), "IS", Literal(None))
        return self._compare("=", other)

    def __ne__(self, other: Any) -> "BinaryOp":  # type: ignore[override]
        if other is None:
            return BinaryOp(self._operand(), "IS NOT", Literal(None))
        return self._compare("!=", other)

    def __lt__(self, other: Any) -> "BinaryOp":
        return self._compare("<", other)

    def __le__(self, other: Any) -> "BinaryOp":
        return self._compare("<=", other)

    def __gt__(self, other: Any) -> "BinaryOp":
        return self._compare(">", other)

    def __ge__(self, other: Any) -> "BinaryOp":
        return self._compare(">=", other)

    def in_(self, values: Any) -> "BinaryOp":
        """``IN`` a list of values or a subquery (``Model.query().select(...)``)."""
        right = Subquery(values) if _is_subquery(values) else Literal(_as_list(values))
        return BinaryOp(self._operand(), "IN", right)

    def not_in(self, values: Any) -> "BinaryOp":
        right = Subquery(values) if _is_subquery(values) else Literal(_as_list(values))
        return BinaryOp(self._operand(), "NOT IN", right)

    def like(self, pattern: str, case_sensitive: Optional[bool] = None) -> "BinaryOp":
        """``LIKE`` with ``%`` (any text) and ``_`` (one character) wildcards.

        ``case_sensitive=None`` keeps the database's own rule: case-insensitive
        on SQLite and on MySQL columns, case-sensitive on PostgreSQL. ``True``
        or ``False`` gives the same result on every database, and then ``\\``
        escapes a wildcard everywhere (``like("100\\%", case_sensitive=False)``).
        """
        return BinaryOp(self._operand(), _like_op(case_sensitive, negate=False), Literal(pattern))

    def not_like(self, pattern: str, case_sensitive: Optional[bool] = None) -> "BinaryOp":
        return BinaryOp(self._operand(), _like_op(case_sensitive, negate=True), Literal(pattern))

    def ilike(self, pattern: str) -> "BinaryOp":
        """Case-insensitive ``LIKE`` on every database; same as ``like(pattern, case_sensitive=False)``."""
        return self.like(pattern, case_sensitive=False)

    def not_ilike(self, pattern: str) -> "BinaryOp":
        return self.not_like(pattern, case_sensitive=False)

    def lower(self) -> "Func":
        """``LOWER(value)``, e.g. ``User.email.lower() == "ada@example.com"`` matches any case."""
        return Func("LOWER", self._operand())

    def upper(self) -> "Func":
        return Func("UPPER", self._operand())

    def between(self, low: Any, high: Any) -> "BinaryOp":
        return BinaryOp(self._operand(), "BETWEEN", Literal((low, high)))

    def is_null(self) -> "BinaryOp":
        return BinaryOp(self._operand(), "IS", Literal(None))

    def is_not_null(self) -> "BinaryOp":
        return BinaryOp(self._operand(), "IS NOT", Literal(None))

    # Arithmetic, e.g. Post.where(...).update(views=Post.views + 1)
    def __add__(self, other: Any) -> "Arithmetic":
        return Arithmetic(self._operand(), "+", as_operand(other))

    def __radd__(self, other: Any) -> "Arithmetic":
        return Arithmetic(as_operand(other), "+", self._operand())

    def __sub__(self, other: Any) -> "Arithmetic":
        return Arithmetic(self._operand(), "-", as_operand(other))

    def __rsub__(self, other: Any) -> "Arithmetic":
        return Arithmetic(as_operand(other), "-", self._operand())

    def __mul__(self, other: Any) -> "Arithmetic":
        return Arithmetic(self._operand(), "*", as_operand(other))

    def __rmul__(self, other: Any) -> "Arithmetic":
        return Arithmetic(as_operand(other), "*", self._operand())

    def __truediv__(self, other: Any) -> "Arithmetic":
        return Arithmetic(self._operand(), "/", as_operand(other))

    def __rtruediv__(self, other: Any) -> "Arithmetic":
        return Arithmetic(as_operand(other), "/", self._operand())


# ---------------------------------------------------------------------------
# Operands
# ---------------------------------------------------------------------------

class ColumnRef(ASTNode):
    def __init__(self, column_name: str, table_name: Optional[str] = None, field: Any = None):
        self.column_name = column_name
        self.table_name = table_name
        # The FieldDescriptor this column came from, used to convert query
        # parameters (e.g. datetime / JSON) the same way values are stored.
        self.field = field

    def full_name(self) -> str:
        if self.table_name:
            return f"{self.table_name}.{self.column_name}"
        return self.column_name

    def __repr__(self) -> str:
        return f"<ColumnRef {self.full_name()}>"


class Literal(ASTNode):
    def __init__(self, value: Any):
        self.value = value

    def __repr__(self) -> str:
        return f"<Literal {self.value!r}>"


class Subquery(ASTNode):
    """A QueryBuilder used as an operand, e.g. ``User.id.in_(subquery)``."""

    def __init__(self, query: Any):
        self.query = query

    def __repr__(self) -> str:
        return f"<Subquery {self.query.model_cls.__name__}>"


class Arithmetic(Comparable, ASTNode):
    """``a + b``, ``a - b``, ``a * b`` or ``a / b``.

    ``/`` is true division on every database (``7 / 2`` is 3.5, as in
    Python), and dividing by zero gives NULL instead of an error.
    """

    OPERATORS = ("+", "-", "*", "/")

    def __init__(self, left: ASTNode, op: str, right: ASTNode):
        if op not in self.OPERATORS:
            raise ValueError(f"Unsupported arithmetic operator: {op!r}")
        self.left = left
        self.op = op
        self.right = right

    def _operand(self) -> ASTNode:
        return self

    def __repr__(self) -> str:
        return f"<Arithmetic ({self.left} {self.op} {self.right})>"


class Func(Comparable, ASTNode):
    """A one-argument SQL function: ``User.name.lower()``, ``User.code.upper()``.

    Usable in conditions and ``order_by()``. SQLite folds ASCII letters only.
    """

    FUNCTIONS = ("LOWER", "UPPER")

    def __init__(self, name: str, arg: ASTNode):
        name = name.upper() if isinstance(name, str) else name
        if name not in self.FUNCTIONS:
            raise ValueError(f"Unsupported function: {name!r}")
        self.name = name
        self.arg = arg

    def _operand(self) -> ASTNode:
        return self

    def __repr__(self) -> str:
        return f"<Func {self.name}({self.arg})>"


_JSON_KEY_RE = re.compile(r"^[A-Za-z0-9_\-]+$")


class JSONPath(Comparable, ASTNode):
    """A value inside a JSON column: ``Product.attrs["dims"]["w"]``, ``Post.meta["tags"][0]``.

    Compiles per dialect (SQLite ``json_extract``, PostgreSQL ``jsonb #>``,
    MySQL ``JSON_EXTRACT``). Comparisons respect JSON types: numbers compare
    as numbers and strings as strings. ``== None`` / ``is_null()`` match both
    a missing key and an explicit JSON ``null``.
    """

    def __init__(self, field: Any, path: Sequence[Any] = (), alias: Optional[str] = None):
        self.field = field
        self.path: Tuple[Any, ...] = tuple(path)
        self.alias: Optional[str] = None
        if alias is not None:
            self._set_alias(alias)

    def __getitem__(self, key: Any) -> "JSONPath":
        if isinstance(key, bool) or not isinstance(key, (str, int)):
            raise TypeError(f"JSON path keys must be strings or array indexes, got {key!r}")
        if isinstance(key, int) and key < 0:
            raise ValueError(f"JSON array indexes must be >= 0, got {key}")
        if isinstance(key, str) and not _JSON_KEY_RE.match(key):
            raise ValueError(f"Unsupported JSON key {key!r}: use letters, digits, '_' or '-'")
        return JSONPath(self.field, self.path + (key,), self.alias)

    def _set_alias(self, alias: str) -> None:
        if not isinstance(alias, str) or not _ALIAS_RE.match(alias):
            raise ValueError(f"Invalid alias: {alias!r}")
        self.alias = alias

    def as_(self, alias: str) -> "JSONPath":
        clone = copy.copy(self)
        clone._set_alias(alias)
        return clone

    @property
    def alias_name(self) -> str:
        if self.alias:
            return self.alias
        return "_".join([str(self.field.name), *(str(p) for p in self.path)])

    def json_path(self) -> str:
        """SQL/JSON path for SQLite and MySQL, e.g. ``$."dims"."w"`` or ``$."tags"[0]``."""
        return "$" + "".join(f"[{p}]" if isinstance(p, int) else f'."{p}"' for p in self.path)

    def pg_path(self) -> str:
        """PostgreSQL text-array path, e.g. ``{dims,w}``."""
        return "{" + ",".join(str(p) for p in self.path) + "}"

    def _operand(self) -> ASTNode:
        if not self.path:
            raise ValueError("Index a JSON column first, e.g. Product.attrs['color']")
        return self

    def __repr__(self) -> str:
        return f"<JSONPath {getattr(self.field, 'name', '?')}{list(self.path)}>"


class Aggregate(Comparable, ASTNode):
    """An aggregate function: usable in ``select()``, ``having()`` and ``order_by()``.

    In ``select()`` it is emitted as ``FUNC(column) AS alias`` so result keys
    are the same on every database; the default alias is ``func_column``
    (``count`` for ``Count()``), override it with ``.as_("name")``.

    Results have the same Python type on every database: COUNT is an int,
    AVG a float, SUM an int over integer columns and a float over float
    columns, MIN / MAX the column's type; over a JSON path SUM / MIN / MAX
    give an int for whole numbers, else a float.
    """

    FUNCTIONS = ("COUNT", "SUM", "AVG", "MIN", "MAX")

    def __init__(self, func: str, column: Any = None, distinct: bool = False, alias: Optional[str] = None):
        func = func.upper()
        if func not in self.FUNCTIONS:
            raise ValueError(f"Unsupported aggregate function: {func!r}")
        if column is None and func != "COUNT":
            raise ValueError(f"{func}() needs a column")
        self.func = func
        self.column = column
        self.distinct = distinct
        self.alias: Optional[str] = None
        if alias is not None:
            self._set_alias(alias)

    def _set_alias(self, alias: str) -> None:
        if not isinstance(alias, str) or not _ALIAS_RE.match(alias):
            raise ValueError(f"Invalid alias: {alias!r}")
        self.alias = alias

    def as_(self, alias: str) -> "Aggregate":
        clone = copy.copy(self)
        clone._set_alias(alias)
        return clone

    @property
    def alias_name(self) -> str:
        if self.alias:
            return self.alias
        if self.column is None:
            return self.func.lower()
        name = self.column if isinstance(self.column, str) else getattr(self.column, "name", "")
        return f"{self.func.lower()}_{str(name).split('.')[-1]}"

    def _operand(self) -> ASTNode:
        return self

    def __repr__(self) -> str:
        return f"<Aggregate {self.func}({self.column!r})>"


class Count(Aggregate):
    def __init__(self, column: Any = None, distinct: bool = False):
        super().__init__("COUNT", column, distinct)


class Sum(Aggregate):
    def __init__(self, column: Any, distinct: bool = False):
        super().__init__("SUM", column, distinct)


class Avg(Aggregate):
    def __init__(self, column: Any, distinct: bool = False):
        super().__init__("AVG", column, distinct)


class Min(Aggregate):
    def __init__(self, column: Any):
        super().__init__("MIN", column)


class Max(Aggregate):
    def __init__(self, column: Any):
        super().__init__("MAX", column)


# ---------------------------------------------------------------------------
# Conditions
# ---------------------------------------------------------------------------

class Condition(ASTNode):
    """A boolean SQL expression; combine with ``&``, ``|`` and ``~``."""

    def __and__(self, other: "Condition") -> "BooleanOp":
        return BooleanOp("AND", [self, other])

    def __or__(self, other: "Condition") -> "BooleanOp":
        return BooleanOp("OR", [self, other])

    def __invert__(self) -> "NotOp":
        return NotOp(self)

    def __bool__(self) -> bool:
        raise TypeError(
            "SQL conditions have no truth value. Combine them with & (and), "
            "| (or) and ~ (not), with parentheses: (User.age > 18) | (User.vip == True)"
        )


class BinaryOp(Condition):
    def __init__(self, left: ASTNode, op: str, right: ASTNode):
        self.left = left
        self.op = op
        self.right = right

    def __repr__(self) -> str:
        return f"<BinaryOp ({self.left} {self.op} {self.right})>"


class BooleanOp(Condition):
    """AND / OR of several conditions (nested ANDs/ORs of the same kind are flattened)."""

    op: str
    conditions: List[Condition]

    def __init__(self, op: str, conditions: Sequence[Condition]):
        if op not in ("AND", "OR"):
            raise ValueError(f"Unsupported boolean operator: {op!r}")
        flat: List[Condition] = []
        for cond in conditions:
            if not isinstance(cond, Condition):
                raise TypeError(f"{op} expects conditions such as User.age > 18, got {cond!r}")
            if isinstance(cond, BooleanOp) and cond.op == op:
                flat.extend(cond.conditions)
            else:
                flat.append(cond)
        if not flat:
            raise ValueError(f"{op} needs at least one condition")
        self.op = op
        self.conditions = flat

    def __repr__(self) -> str:
        return f"<BooleanOp {self.op} {self.conditions}>"


class NotOp(Condition):
    def __init__(self, condition: Condition):
        if not isinstance(condition, Condition):
            raise TypeError(f"NOT expects a condition, got {condition!r}")
        self.condition = condition

    def __repr__(self) -> str:
        return f"<NotOp {self.condition}>"


class Raw(Condition):
    """A raw SQL condition with ``?`` placeholders, e.g. ``Raw("lower(name) = ?", "ada")``.

    The SQL text is inserted verbatim (never build it from user input); the
    parameters are always bound.
    """

    def __init__(self, sql: str, *params: Any):
        if not isinstance(sql, str):
            raise TypeError("Raw() expects an SQL string")
        self.sql = sql
        self.params: Tuple[Any, ...] = params

    def __repr__(self) -> str:
        return f"<Raw {self.sql!r} {self.params!r}>"


def and_(*conditions: Condition) -> BooleanOp:
    return BooleanOp("AND", conditions)


def or_(*conditions: Condition) -> BooleanOp:
    return BooleanOp("OR", conditions)


def not_(condition: Condition) -> NotOp:
    return NotOp(condition)


class SelectQuery(ASTNode):
    """Unused; kept for backwards compatibility."""

    def __init__(
        self,
        table_name: str,
        columns: Optional[List[str]] = None,
        wheres: Optional[List[BinaryOp]] = None,
        joins: Optional[List[Tuple[str, str, str]]] = None,
        order_bys: Optional[List[Tuple[str, str]]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ):
        self.table_name = table_name
        self.columns = columns or []
        self.wheres = wheres or []
        self.joins = joins or []
        self.order_bys = order_bys or []
        self.limit = limit
        self.offset = offset
