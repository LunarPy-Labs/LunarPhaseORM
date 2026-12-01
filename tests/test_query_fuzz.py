"""Differential fuzzing of the query compiler.

Random queries run against the database and against a Python model of the
SQL semantics; any difference points at a compilation bug (parentheses,
precedence, NULL handling, parameter order, dialect quirks). Four families:

* WHERE: AND / OR / NOT trees over int, float, text, datetime, boolean and
  JSON-path values (IN, BETWEEN, LIKE / ILIKE, NULL checks, column
  comparisons, arithmetic incl. division by zero, lower() / upper(), keyword
  conditions, or_where), using three-valued logic.
* ORDER BY (columns and expressions, nulls="first"/"last") + LIMIT / OFFSET.
* GROUP BY + HAVING with COUNT / SUM / MIN / MAX / AVG, incl. JSON keys,
  checking result types as well as values.
* UNION / UNION ALL / INTERSECT / EXCEPT, with limited members and
  ordered / limited results.
* values() / sum() / avg() / min() / max() return the same Python types
  everywhere.

Runs on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set.
Column ``s`` holds lowercase ASCII words, so it sorts and compares alike
everywhere; ``t`` mixes upper and lower case, and the model encodes each
database's own case rules for ``==`` and plain ``like()``, while ``ilike()``,
``like(case_sensitive=...)`` and ``lower()`` / ``upper()`` must agree.
"""
import functools
import math
import operator
import os
import random
import re
from datetime import datetime

import pytest
import pytest_asyncio

from lunarphase import (
    Avg,
    BooleanField,
    Count,
    DateTimeField,
    FloatField,
    IntegerField,
    JSONField,
    Max,
    Min,
    Model,
    StringField,
    Sum,
    and_,
    create_engine,
    get_engine,
    not_,
    or_,
)
from lunarphase.migrations.diff import MigrationDiff


class FzRow(Model):
    __tablename__ = "fz_rows"
    a = IntegerField()
    b = IntegerField()
    s = StringField()
    t = StringField()
    f = FloatField()
    d = DateTimeField()
    flag = BooleanField()
    meta = JSONField()


ENGINES = [pytest.param("sqlite:///:memory:", id="sqlite")] + [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]

INTS_A = [-3, -2, -1, 0, 1, 2, 3]
INTS_B = [-2, 0, 1, 2, 4]
WORDS = ["apple", "banana", "cherry", "date", "fig", "grape", "kiwi", "lemon"]
T_WORDS = ["Apple", "apple", "APPLE", "bAnAnA", "Banana", "Cherry", "KIWI", "kiwi", "Snake_Case", "snakeXcase"]
# LIKE patterns without backslashes (plain like() escapes differ: none on SQLite)
# and with backslash escapes (ilike() / like(case_sensitive=...) only).
PLAIN_PATTERNS = ["a%", "A%", "%an%", "%AN%", "_i%", "%e", "%E", "k_wi", "K_WI", "%", "snake_case", "SNAKE%", "%x%"]
ESCAPED_PATTERNS = ["snake\\_case", "SNAKE\\_%", "%\\%%", "%\\_%", "\\a%"]
FLOATS = [-1.5, -0.25, 0.0, 0.5, 1.25, 2.0]  # exactly representable
DATES = [datetime(2025, 12, 31, 23, 59, 59), datetime(2026, 1, 1, 8), datetime(2026, 1, 1, 12),
         datetime(2026, 1, 2, 8), datetime(2026, 2, 1, 0)]
_MISSING = object()


def make_rows(rng):
    rows = []
    for _ in range(80):
        meta = {}
        n_kind = rng.random()
        if n_kind < 0.6:
            meta["n"] = rng.choice([-2, -1, 0, 1, 2])
        elif n_kind < 0.8:
            meta["n"] = None  # explicit JSON null
        if rng.random() < 0.75:
            meta["tag"] = rng.choice(WORDS[:4])
        if rng.random() < 0.6:
            meta["t"] = rng.choice(T_WORDS)
        rows.append({
            "a": rng.choice([None] + INTS_A),
            "b": rng.choice([None] + INTS_B),
            "s": rng.choice([None] + WORDS),
            "t": rng.choice([None] + T_WORDS),
            "f": rng.choice([None] + FLOATS),
            "d": rng.choice([None] + DATES),
            "flag": rng.choice([None, True, False]),
            "meta": meta,
        })
    return rows


# Column accessors: (query expression, python getter). JSON null and a missing
# key are both SQL NULL.
COLUMNS = {
    "a": (lambda: FzRow.a, lambda r: r["a"]),
    "b": (lambda: FzRow.b, lambda r: r["b"]),
    "s": (lambda: FzRow.s, lambda r: r["s"]),
    "t": (lambda: FzRow.t, lambda r: r["t"]),
    "f": (lambda: FzRow.f, lambda r: r["f"]),
    "d": (lambda: FzRow.d, lambda r: r["d"]),
    "flag": (lambda: FzRow.flag, lambda r: r["flag"]),
    "meta_n": (lambda: FzRow.meta["n"], lambda r: r["meta"].get("n")),
    "meta_tag": (lambda: FzRow.meta["tag"], lambda r: r["meta"].get("tag")),
    "meta_t": (lambda: FzRow.meta["t"], lambda r: r["meta"].get("t")),
}
DOMAINS = {"a": INTS_A, "b": INTS_B, "s": WORDS, "f": FLOATS, "d": DATES, "meta_n": [-2, -1, 0, 1, 2],
           "meta_tag": WORDS[:4]}


# --- SQL three-valued logic ---------------------------------------------------
_CMP = {"=": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def _and(values):
    if any(v is False for v in values):
        return False
    return None if any(v is None for v in values) else True


def _or(values):
    if any(v is True for v in values):
        return True
    return None if any(v is None for v in values) else False


def _like(value, pattern, ci=False, escapes=False):
    parts, i = [], 0
    while i < len(pattern):
        c = pattern[i]
        if escapes and c == "\\":
            i += 1
            parts.append(re.escape(pattern[i]))
        else:
            parts.append(".*" if c == "%" else "." if c == "_" else re.escape(c))
        i += 1
    return re.fullmatch("".join(parts), value, re.DOTALL | (re.IGNORECASE if ci else 0)) is not None


def _div(x, y):
    return None if x is None or y is None or y == 0 else x / y


def case_rules(dialect, name):
    """(plain LIKE ignores case, == ignores case) for column ``t`` or JSON ``meta_t``.

    SQLite's LIKE ignores ASCII case, MySQL's default collation ignores case
    for LIKE and =, PostgreSQL respects case. JSON values are compared as
    JSON (case-sensitive) and MySQL's JSON text uses a binary collation.
    """
    if name == "t":
        return dialect in ("sqlite", "mysql"), dialect == "mysql"
    return dialect == "sqlite", False


def _apply_op(expr, op, value):
    return {"=": lambda: expr == value, "!=": lambda: expr != value, "<": lambda: expr < value,
            "<=": lambda: expr <= value, ">": lambda: expr > value, ">=": lambda: expr >= value}[op]()


class Gen:
    """Builds random conditions together with their Python predicates."""

    def __init__(self, rng, dialect):
        self.rng = rng
        self.dialect = dialect

    def text_leaf(self):
        """Case-sensitivity rules: plain like() / == per dialect, ilike() etc. everywhere alike."""
        r = self.rng
        name = r.choice(["t", "meta_t"])
        expr, get = COLUMNS[name]
        like_ci, eq_ci = case_rules(self.dialect, name)
        negate = r.random() < 0.3
        variant = r.choice(["like", "like_cs", "ilike", "eq", "in", "lower_eq", "upper_eq", "lower_in",
                            "lower_like", "lower_cmp"])
        if variant == "like":
            pattern = r.choice(PLAIN_PATTERNS)
            cond = expr().not_like(pattern) if negate else expr().like(pattern)
            match = (lambda v: _like(v, pattern, ci=like_ci))
        elif variant in ("like_cs", "ilike"):
            pattern = r.choice(PLAIN_PATTERNS + ESCAPED_PATTERNS)
            cs = variant == "like_cs"
            if cs or r.random() < 0.5:
                cond = (expr().not_like(pattern, case_sensitive=cs) if negate
                        else expr().like(pattern, case_sensitive=cs))
            else:
                cond = expr().not_ilike(pattern) if negate else expr().ilike(pattern)
            match = (lambda v: _like(v, pattern, ci=not cs, escapes=True))
        elif variant == "eq":
            word = r.choice(T_WORDS)
            cond = (expr() != word) if negate else (expr() == word)
            match = (lambda v: (v.lower() == word.lower()) if eq_ci else v == word)
        elif variant == "in":
            words = r.sample(T_WORDS, r.randint(0, 3))
            cond = expr().not_in(words) if negate else expr().in_(words)
            if not words:
                return cond, (lambda row: negate)
            match = (lambda v: any((v.lower() == w.lower()) if eq_ci else v == w for w in words))
        elif variant in ("lower_eq", "upper_eq"):
            fold = str.lower if variant == "lower_eq" else str.upper
            word = fold(r.choice(T_WORDS))
            folded = expr().lower() if variant == "lower_eq" else expr().upper()
            cond = (folded != word) if negate else (folded == word)
            match = (lambda v: fold(v) == word)
        elif variant == "lower_in":
            words = [w.lower() for w in r.sample(T_WORDS, r.randint(1, 3))]
            cond = expr().lower().not_in(words) if negate else expr().lower().in_(words)
            match = (lambda v: v.lower() in words)
        elif variant == "lower_like":
            pattern = r.choice(PLAIN_PATTERNS).lower()
            cond = expr().lower().not_like(pattern) if negate else expr().lower().like(pattern)
            match = (lambda v: _like(v.lower(), pattern))
        else:  # lower_cmp: lowercase ASCII words sort alike under every collation used here
            word, op = r.choice(T_WORDS).lower(), r.choice(["<", "<=", ">", ">="])
            negate = False
            cond = _apply_op(expr().lower(), op, word)
            match = (lambda v: _CMP[op](v.lower(), word))
        return cond, (lambda row: None if get(row) is None else (match(get(row)) != negate))

    def div_leaf(self):
        """True division everywhere; dividing by zero (column or literal) is NULL."""
        r = self.rng
        variant = r.choice(["cols", "lit", "rlit", "float"])
        if variant == "cols":
            expr, value = FzRow.a / FzRow.b, (lambda row: _div(row["a"], row["b"]))
        elif variant == "lit":
            k = r.choice([2, 4, -2, 0])
            expr, value = FzRow.a / k, (lambda row: _div(row["a"], k))
        elif variant == "rlit":
            k = r.choice([3, -1, 0])
            expr, value = k / FzRow.b, (lambda row: _div(k, row["b"]))
        else:
            expr, value = FzRow.f / FzRow.b, (lambda row: _div(row["f"], row["b"]))
        op, threshold = r.choice(list(_CMP)), r.choice([-1.5, -0.5, 0, 0.5, 0.75, 1, 1.5])

        def pred(row):
            v = value(row)
            return None if v is None else _CMP[op](v, threshold)
        return _apply_op(expr, op, threshold), pred

    def leaf(self, allow_keywords=False):
        r = self.rng
        kinds = ["cmp", "cmp", "cmp", "null", "in", "between", "like", "flag", "col", "arith", "text", "text", "div"]
        if allow_keywords:
            kinds.append("kw")
        kind = r.choice(kinds)
        if kind == "text":
            return self.text_leaf()
        if kind == "div":
            return self.div_leaf()
        if kind == "cmp":
            name = r.choice(["a", "b", "f", "d", "s", "meta_n", "meta_tag"])
            expr, get = COLUMNS[name]
            value = r.choice(DOMAINS[name])
            op = r.choice(list(_CMP)) if name != "meta_tag" else r.choice(["=", "!="])
            return _apply_op(expr(), op, value), (
                lambda row: None if get(row) is None else _CMP[op](get(row), value))
        if kind == "null":
            name = r.choice(list(COLUMNS))
            expr, get = COLUMNS[name]
            negate = r.random() < 0.5
            style = r.choice(["op", "method"])
            if style == "op":
                cond = (expr() != None) if negate else (expr() == None)  # noqa: E711
            else:
                cond = expr().is_not_null() if negate else expr().is_null()
            return cond, (lambda row: (get(row) is not None) if negate else (get(row) is None))
        if kind == "in":
            name = r.choice(["a", "s", "meta_n", "meta_tag"])
            expr, get = COLUMNS[name]
            values = r.sample(DOMAINS[name], r.randint(0, 3))
            negate = r.random() < 0.4
            cond = expr().not_in(values) if negate else expr().in_(values)

            def pred(row):
                if not values:
                    return negate
                v = get(row)
                if v is None:
                    return None
                return (v not in values) if negate else (v in values)
            return cond, pred
        if kind == "between":
            name = r.choice(["b", "f", "d", "meta_n"])
            expr, get = COLUMNS[name]
            lo, hi = sorted(r.sample(DOMAINS[name], 2))
            return expr().between(lo, hi), (lambda row: None if get(row) is None else lo <= get(row) <= hi)
        if kind == "like":
            name = r.choice(["s", "meta_tag"])
            expr, get = COLUMNS[name]
            pattern = r.choice(["a%", "%e", "%an%", "_i%", "%", "k_wi", "%rr%", "d%"])
            negate = r.random() < 0.3
            cond = expr().not_like(pattern) if negate else expr().like(pattern)
            return cond, (lambda row: None if get(row) is None else (_like(get(row), pattern) != negate))
        if kind == "flag":
            value, op = r.choice([True, False]), r.choice(["=", "!="])
            return _apply_op(FzRow.flag, op, value), (
                lambda row: None if row["flag"] is None else _CMP[op](row["flag"], value))
        if kind == "col":
            op = r.choice(list(_CMP))
            return _apply_op(FzRow.a, op, FzRow.b), (
                lambda row: None if row["a"] is None or row["b"] is None else _CMP[op](row["a"], row["b"]))
        if kind == "arith":
            k = r.randint(-2, 2)
            return (FzRow.a + k > FzRow.b), (
                lambda row: None if row["a"] is None or row["b"] is None else row["a"] + k > row["b"])
        value = r.choice([None, r.choice(INTS_A)])  # keyword condition; None compiles to IS NULL
        return ("kw", {"a": value}), (
            lambda row: (row["a"] is None) if value is None else (None if row["a"] is None else row["a"] == value))

    def tree(self, depth=0):
        r = self.rng
        if depth >= 3 or r.random() < 0.35:
            return self.leaf()
        kind = r.choice(["and", "or", "not", "and_fn", "or_fn"])
        if kind == "not":
            cond, pred = self.tree(depth + 1)
            return (~cond if r.random() < 0.5 else not_(cond)), (lambda row: None if pred(row) is None else not pred(row))
        parts = [self.tree(depth + 1) for _ in range(r.randint(2, 3))]
        conds, preds = [c for c, _ in parts], [p for _, p in parts]
        if kind in ("and", "and_fn"):
            combined = and_(*conds) if kind == "and_fn" else functools.reduce(operator.and_, conds)
            return combined, (lambda row: _and([p(row) for p in preds]))
        combined = or_(*conds) if kind == "or_fn" else functools.reduce(operator.or_, conds)
        return combined, (lambda row: _or([p(row) for p in preds]))

    def filtered(self):
        """A WHERE query (sometimes with or_where) and the predicate rows must satisfy."""
        cond, pred = self.tree()
        query = FzRow.where(cond)
        if self.rng.random() < 0.3:
            extra, extra_pred = self.leaf(allow_keywords=True)
            query = query.or_where(**extra[1]) if isinstance(extra, tuple) else query.or_where(extra)
            pred = (lambda row, p=pred, e=extra_pred: _or([p(row), e(row)]))
        return query, (lambda row, p=pred: p(row) is True)


# --- fixtures -----------------------------------------------------------------

@pytest_asyncio.fixture(params=ENGINES)
async def data(request):
    engine = create_engine(request.param)
    await engine.execute("DROP TABLE IF EXISTS fz_rows")
    for sql in (await MigrationDiff.generate_diff([FzRow]))[0]:
        await engine.execute(sql)
    rows = make_rows(random.Random(1234))
    await FzRow.bulk_create([dict(r) for r in rows])
    stored = await FzRow.query().order_by("id").all()  # ids, regardless of the dialect's bulk_create
    yield [dict(r, id=item.id) for r, item in zip(rows, stored)]
    await engine.execute("DROP TABLE IF EXISTS fz_rows")


def nulls_first(dialect):
    # Ascending order: SQLite and MySQL put NULL first, PostgreSQL last.
    return dialect != "postgres"


# --- 1. WHERE -------------------------------------------------------------------

@pytest.mark.asyncio
async def test_where_matches_sql_semantics(data):
    gen = Gen(random.Random(42), get_engine().dialect)
    for case in range(300):
        query, keep = gen.filtered()
        expected = sorted(row["id"] for row in data if keep(row))
        got = sorted(item.id for item in await query.all())
        assert got == expected, f"case {case}: {query._compile_sql()}"
        assert await query.count() == len(expected), f"case {case}: count"
        assert await query.exists() is bool(expected), f"case {case}: exists"


# --- 2. ORDER BY + LIMIT / OFFSET -------------------------------------------------

def _order_key(dialect, spec):
    """Sort key for [(getter, descending, nulls)], nulls None meaning the dialect's default."""
    def compare(x, y):
        for get, descending, nulls in spec:
            vx, vy = get(x), get(y)
            if vx == vy or (vx is None and vy is None):
                continue
            if vx is None or vy is None:
                first = (nulls_first(dialect) != descending) if nulls is None else nulls == "first"
                return -1 if (vx is None) == first else 1
            result = -1 if vx < vy else 1
            return -result if descending else result
        return 0
    return functools.cmp_to_key(compare)


# name -> (order_by argument, python getter)
ORDER_KEYS = {
    **{name: ((lambda n=name: n), COLUMNS[name][1]) for name in ("a", "b", "s", "f", "d", "flag")},
    "meta_n": COLUMNS["meta_n"],
    "t_lower": (lambda: FzRow.t.lower(), lambda r: None if r["t"] is None else r["t"].lower()),
    "a_div_b": (lambda: FzRow.a / FzRow.b, lambda r: _div(r["a"], r["b"])),
}


@pytest.mark.asyncio
async def test_order_limit_offset_match(data):
    dialect = get_engine().dialect
    gen = Gen(random.Random(7), dialect)
    for case in range(200):
        query, keep = gen.filtered()
        spec = []
        for name in gen.rng.sample(list(ORDER_KEYS), gen.rng.randint(1, 2)):
            descending = gen.rng.random() < 0.5
            nulls = gen.rng.choice([None, None, "first", "last"])
            item, get = ORDER_KEYS[name]
            query = query.order_by(item(), "desc" if descending else "asc", nulls=nulls)
            spec.append((get, descending, nulls))
        query = query.order_by("id")
        spec.append((lambda r: r["id"], False, None))
        limit = gen.rng.choice([None, 0, 1, 5, 20])
        offset = gen.rng.choice([None, 0, 3, 50])
        if limit is not None:
            query = query.limit(limit)
        if offset is not None:
            query = query.offset(offset)

        rows = sorted((r for r in data if keep(r)), key=_order_key(dialect, spec))
        start = offset or 0
        rows = rows[start:start + limit] if limit is not None else rows[start:]
        expected = [r["id"] for r in rows]
        got = [item.id for item in await query.all()]
        assert got == expected, f"case {case}: {query._compile_sql()}"


# --- 3. GROUP BY + HAVING ---------------------------------------------------------

KEY_TYPES = {"a": int, "s": str, "flag": bool, "meta_tag": str}
AGG_TYPES = {"cnt": int, "cnt_b": int, "sum_b": int, "min_b": int, "max_b": int, "avg_b": float,
             "sum_f": float, "min_d": datetime, "max_n": int, "sum_n": int, "avg_n": float}


def _aggregate(rows):
    bs = [r["b"] for r in rows if r["b"] is not None]
    fs = [r["f"] for r in rows if r["f"] is not None]
    ds = [r["d"] for r in rows if r["d"] is not None]
    ns = [r["meta"]["n"] for r in rows if r["meta"].get("n") is not None]
    return {
        "cnt": len(rows), "cnt_b": len(bs),
        "sum_b": sum(bs) if bs else None, "min_b": min(bs) if bs else None,
        "max_b": max(bs) if bs else None, "avg_b": (sum(bs) / len(bs)) if bs else None,
        "sum_f": sum(fs) if fs else None, "min_d": min(ds) if ds else None,
        "max_n": max(ns) if ns else None, "sum_n": sum(ns) if ns else None,
        "avg_n": (sum(ns) / len(ns)) if ns else None,
    }


def _same(got, expected):
    """Same value and the same Python type (no Decimal, no 0/1 for booleans)."""
    if got is None or expected is None:
        return got is None and expected is None
    if type(got) is not type(expected):
        return False
    if isinstance(expected, float):
        return math.isclose(got, expected, rel_tol=1e-12, abs_tol=0.0)
    return got == expected


@pytest.mark.asyncio
async def test_group_by_having_match(data):
    gen = Gen(random.Random(99), get_engine().dialect)
    for case in range(150):
        query, keep = gen.filtered()
        key_name = gen.rng.choice(["a", "s", "flag", "meta_tag"])
        key_expr, key_get = COLUMNS[key_name]
        key_select = key_expr().as_("k") if key_name == "meta_tag" else key_name
        query = query.group_by(key_expr()).select(
            key_select, Count().as_("cnt"), Count(FzRow.b).as_("cnt_b"), Sum(FzRow.b).as_("sum_b"),
            Min(FzRow.b).as_("min_b"), Max(FzRow.b).as_("max_b"), Avg(FzRow.b).as_("avg_b"),
            Sum(FzRow.f).as_("sum_f"), Min(FzRow.d).as_("min_d"), Max(FzRow.meta["n"]).as_("max_n"),
            Sum(FzRow.meta["n"]).as_("sum_n"), Avg(FzRow.meta["n"]).as_("avg_n"),
        )

        having = None
        if gen.rng.random() < 0.7:
            threshold = gen.rng.randint(0, 4)
            fraction = gen.rng.choice([0.5, 4 / 3, 1.5, 5 / 3])  # MySQL's plain AVG rounds 4/3 to 1.3333
            options = [
                (Count() > threshold, lambda agg: agg["cnt"] > threshold),
                (Sum(FzRow.b) >= threshold, lambda agg: None if agg["sum_b"] is None else agg["sum_b"] >= threshold),
                (Max(FzRow.b) < threshold, lambda agg: None if agg["max_b"] is None else agg["max_b"] < threshold),
                (Count(FzRow.b) == threshold, lambda agg: agg["cnt_b"] == threshold),
                (Avg(FzRow.b) >= fraction, lambda agg: None if agg["avg_b"] is None else agg["avg_b"] >= fraction),
                (Max(FzRow.meta["n"]) >= threshold - 2,
                 lambda agg: None if agg["max_n"] is None else agg["max_n"] >= threshold - 2),
                (Sum(FzRow.meta["n"]) < threshold - 2,
                 lambda agg: None if agg["sum_n"] is None else agg["sum_n"] < threshold - 2),
            ]
            picked = gen.rng.sample(options, gen.rng.randint(1, 2))
            if len(picked) == 2 and gen.rng.random() < 0.5:
                cond = picked[0][0] | picked[1][0]
                having = (lambda agg, p=picked: _or([p[0][1](agg), p[1][1](agg)]))
            else:
                cond = and_(*(c for c, _ in picked))
                having = (lambda agg, p=picked: _and([check(agg) for _, check in p]))
            query = query.having(cond)

        groups = {}
        for row in data:
            if keep(row):
                groups.setdefault(key_get(row), []).append(row)
        expected = {}
        for key, rows in groups.items():
            agg = _aggregate(rows)
            if having is None or having(agg) is True:
                expected[key] = agg

        got = {}
        for row in await query.values():
            key = row["k"] if key_name == "meta_tag" else row[key_name]
            assert key is None or type(key) is KEY_TYPES[key_name], f"group key {key!r}"
            got[key] = {name: row[name] for name in AGG_TYPES}

        where = f"case {case}: {query._compile_sql()}"
        assert set(got) == set(expected), where
        for key, agg in expected.items():
            for name, value in agg.items():
                assert _same(got[key][name], value), f"{where} group {key!r} {name}: {got[key][name]!r} != {value!r}"


# --- 4. Set operations -------------------------------------------------------------

@pytest.mark.asyncio
async def test_set_operations_match(data):
    dialect = get_engine().dialect
    gen = Gen(random.Random(2024), dialect)
    by_id = {row["id"]: row for row in data}
    for case in range(150):
        members = []
        for _ in range(gen.rng.randint(2, 3)):
            query, keep = gen.filtered()
            ids = sorted(r["id"] for r in data if keep(r))
            if gen.rng.random() < 0.3:  # a member with its own ORDER BY / LIMIT (wrapped as a subquery)
                k = gen.rng.randint(0, 6)
                descending = gen.rng.random() < 0.5
                query = query.order_by("id", "desc" if descending else "asc").limit(k)
                ids = sorted(ids, reverse=descending)[:k]
            members.append((query, ids))

        compound, result = members[0][0], list(members[0][1])
        for query, ids in members[1:]:
            op = gen.rng.choice(["union", "union_all", "intersect", "except_"])
            compound = getattr(compound, op)(query)
            if op == "union":
                result = sorted(set(result) | set(ids))
            elif op == "union_all":
                result = result + ids
            elif op == "intersect":
                result = sorted(set(result) & set(ids))
            else:
                result = sorted(set(result) - set(ids))

        total = len(result)  # count() ignores ORDER BY / LIMIT / OFFSET, as for QueryBuilder
        ordered = gen.rng.random() < 0.5
        if ordered:
            spec = []
            if gen.rng.random() < 0.6:  # a nullable result column first, NULLs placed explicitly or not
                name = gen.rng.choice(["a", "f", "s"])
                descending = gen.rng.random() < 0.5
                nulls = gen.rng.choice([None, "first", "last"])
                compound = compound.order_by(name, "desc" if descending else "asc", nulls=nulls)
                spec.append((lambda i, n=name: by_id[i][n], descending, nulls))
            compound = compound.order_by("id")
            spec.append((lambda i: i, False, None))
            result = sorted(result, key=_order_key(dialect, spec))
            limit, offset = gen.rng.choice([None, 3, 10]), gen.rng.choice([None, 2])
            if limit is not None:
                compound = compound.limit(limit)
            if offset is not None:
                compound = compound.offset(offset)
            result = result[offset or 0:][:limit] if limit is not None else result[offset or 0:]

        got = [item.id for item in await compound.all()]
        where = f"case {case}: {compound._compile_sql()}"
        assert (got if ordered else sorted(got)) == (result if ordered else sorted(result)), where
        assert await compound.count() == total, f"{where} count"
        assert all(i in by_id for i in got)


# --- 5. Result types ---------------------------------------------------------------

ROW_KEYS = ("id", "a", "b", "s", "t", "f", "d", "flag", "meta")


def _assert_row(got, expected, keys, where=""):
    for key in keys:
        assert _same(got[key], expected[key]), f"{where} {key}: {got[key]!r} != {expected[key]!r}"


@pytest.mark.asyncio
async def test_values_types_match(data):
    by_id = {row["id"]: row for row in data}

    rows = await FzRow.query().order_by("id").values()
    assert [r["id"] for r in rows] == sorted(by_id)
    for row in rows:
        _assert_row(row, by_id[row["id"]], ROW_KEYS, "values()")

    # Columns given as names, qualified names and fields; a JSON path.
    rows = await FzRow.where(FzRow.flag.is_not_null()).order_by("id").values(
        "id", FzRow.d, "fz_rows.flag", FzRow.meta, FzRow.meta["n"].as_("n"))
    assert [r["id"] for r in rows] == sorted(i for i, r in by_id.items() if r["flag"] is not None)
    for row in rows:
        _assert_row(row, by_id[row["id"]], ("d", "flag", "meta"), "values(fields)")
        assert _same(row["n"], by_id[row["id"]]["meta"].get("n"))

    compound = FzRow.where(FzRow.a > 0).union_all(FzRow.where(FzRow.b > 0))
    rows = await compound.values()
    expected = [i for i, r in by_id.items() if r["a"] is not None and r["a"] > 0]
    expected += [i for i, r in by_id.items() if r["b"] is not None and r["b"] > 0]
    assert sorted(r["id"] for r in rows) == sorted(expected)
    for row in rows:
        _assert_row(row, by_id[row["id"]], ROW_KEYS, "compound values()")


@pytest.mark.asyncio
async def test_aggregate_shortcut_types_match(data):
    agg = _aggregate(data)
    q = FzRow.query()
    assert _same(await q.count(), agg["cnt"])
    assert _same(await q.sum(FzRow.b), agg["sum_b"])
    assert _same(await q.sum("b"), agg["sum_b"])
    assert _same(await q.avg(FzRow.b), agg["avg_b"])
    assert _same(await q.min(FzRow.b), agg["min_b"])
    assert _same(await q.sum(FzRow.f), agg["sum_f"])
    assert _same(await q.min(FzRow.d), agg["min_d"])
    assert _same(await q.max(FzRow.d), max(r["d"] for r in data if r["d"] is not None))
    assert _same(await q.max(FzRow.meta["n"]), agg["max_n"])
    assert _same(await q.min(FzRow.meta["n"]), min(r["meta"]["n"] for r in data if r["meta"].get("n") is not None))
    assert _same(await q.sum(FzRow.meta["n"]), agg["sum_n"])
    assert _same(await q.avg(FzRow.meta["n"]), agg["avg_n"])
    empty = FzRow.where(FzRow.a == 999)
    for func in (empty.sum, empty.avg, empty.min, empty.max):
        assert await func(FzRow.b) is None
