"""Differential fuzzing of the query compiler.

Random queries run against the database and against a Python model of the
SQL semantics; any difference points at a compilation bug (parentheses,
precedence, NULL handling, parameter order, dialect quirks). Four families:

* WHERE: AND / OR / NOT trees over int, float, text, datetime, boolean and
  JSON-path values (IN, BETWEEN, LIKE, NULL checks, column comparisons,
  arithmetic, keyword conditions, or_where), using three-valued logic.
* ORDER BY + LIMIT / OFFSET, with each dialect's NULL placement.
* GROUP BY + HAVING with COUNT / SUM / MIN / MAX / AVG, incl. JSON keys.
* UNION / UNION ALL / INTERSECT / EXCEPT, with limited members and
  ordered / limited results.

Runs on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set.
Strings are lowercase ASCII so collation differences between databases
(case sensitivity, accent rules) do not affect the outcome.
"""
import functools
import math
import operator
import os
import random
import re
from datetime import datetime
from decimal import Decimal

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
        rows.append({
            "a": rng.choice([None] + INTS_A),
            "b": rng.choice([None] + INTS_B),
            "s": rng.choice([None] + WORDS),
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
    "f": (lambda: FzRow.f, lambda r: r["f"]),
    "d": (lambda: FzRow.d, lambda r: r["d"]),
    "flag": (lambda: FzRow.flag, lambda r: r["flag"]),
    "meta_n": (lambda: FzRow.meta["n"], lambda r: r["meta"].get("n")),
    "meta_tag": (lambda: FzRow.meta["tag"], lambda r: r["meta"].get("tag")),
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


def _like(value, pattern):
    regex = "^" + "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in pattern) + "$"
    return re.match(regex, value, re.DOTALL) is not None


def _apply_op(expr, op, value):
    return {"=": lambda: expr == value, "!=": lambda: expr != value, "<": lambda: expr < value,
            "<=": lambda: expr <= value, ">": lambda: expr > value, ">=": lambda: expr >= value}[op]()


class Gen:
    """Builds random conditions together with their Python predicates."""

    def __init__(self, rng):
        self.rng = rng

    def leaf(self, allow_keywords=False):
        r = self.rng
        kinds = ["cmp", "cmp", "cmp", "null", "in", "between", "like", "flag", "col", "arith"]
        if allow_keywords:
            kinds.append("kw")
        kind = r.choice(kinds)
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
    gen = Gen(random.Random(42))
    for case in range(300):
        query, keep = gen.filtered()
        expected = sorted(row["id"] for row in data if keep(row))
        got = sorted(item.id for item in await query.all())
        assert got == expected, f"case {case}: {query._compile_sql()}"
        assert await query.count() == len(expected), f"case {case}: count"
        assert await query.exists() is bool(expected), f"case {case}: exists"


# --- 2. ORDER BY + LIMIT / OFFSET -------------------------------------------------

def _order_key(dialect, getters_and_directions):
    first = nulls_first(dialect)

    def compare(x, y):
        for get, descending in getters_and_directions:
            vx, vy = get(x), get(y)
            if vx == vy or (vx is None and vy is None):
                continue
            if vx is None or vy is None:
                result = -1 if (vx is None) == first else 1  # NULL placement for ascending order
            else:
                result = -1 if vx < vy else 1
            return -result if descending else result
        return 0
    return functools.cmp_to_key(compare)


@pytest.mark.asyncio
async def test_order_limit_offset_match(data):
    dialect = get_engine().dialect
    gen = Gen(random.Random(7))
    for case in range(150):
        query, keep = gen.filtered()
        spec = []
        for name in gen.rng.sample(["a", "b", "s", "f", "d", "flag", "meta_n"], gen.rng.randint(1, 2)):
            descending = gen.rng.random() < 0.5
            expr, get = COLUMNS[name]
            query = query.order_by(expr() if name == "meta_n" else name, "desc" if descending else "asc")
            spec.append((get, descending))
        query = query.order_by("id")
        spec.append((lambda r: r["id"], False))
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

def _num(value):
    if value is None:
        return None
    if isinstance(value, (bool,)):
        return int(value)
    return float(value) if isinstance(value, (Decimal, float)) else value


def _aggregate(rows):
    bs = [r["b"] for r in rows if r["b"] is not None]
    return {
        "cnt": len(rows), "cnt_b": len(bs),
        "sum_b": sum(bs) if bs else None, "min_b": min(bs) if bs else None,
        "max_b": max(bs) if bs else None, "avg_b": (sum(bs) / len(bs)) if bs else None,
    }


def _same(x, y):
    if x is None or y is None:
        return x is None and y is None
    # MySQL rounds AVG to div_precision_increment (4) decimal places.
    return math.isclose(float(x), float(y), rel_tol=1e-9, abs_tol=1e-4)


@pytest.mark.asyncio
async def test_group_by_having_match(data):
    gen = Gen(random.Random(99))
    for case in range(150):
        query, keep = gen.filtered()
        key_name = gen.rng.choice(["a", "s", "flag", "meta_tag"])
        key_expr, key_get = COLUMNS[key_name]
        key_select = key_expr().as_("k") if key_name == "meta_tag" else key_name
        query = query.group_by(key_expr()).select(
            key_select, Count().as_("cnt"), Count(FzRow.b).as_("cnt_b"), Sum(FzRow.b).as_("sum_b"),
            Min(FzRow.b).as_("min_b"), Max(FzRow.b).as_("max_b"), Avg(FzRow.b).as_("avg_b"),
        )

        having = None
        if gen.rng.random() < 0.7:
            threshold = gen.rng.randint(0, 4)
            options = [
                (Count() > threshold, lambda agg: agg["cnt"] > threshold),
                (Sum(FzRow.b) >= threshold, lambda agg: None if agg["sum_b"] is None else agg["sum_b"] >= threshold),
                (Max(FzRow.b) < threshold, lambda agg: None if agg["max_b"] is None else agg["max_b"] < threshold),
                (Count(FzRow.b) == threshold, lambda agg: agg["cnt_b"] == threshold),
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
            if key_name == "flag" and key is not None:
                key = bool(key)  # SQLite/MySQL return 0/1 from values()
            got[key] = {name: _num(row[name]) for name in ("cnt", "cnt_b", "sum_b", "min_b", "max_b", "avg_b")}

        where = f"case {case}: {query._compile_sql()}"
        assert set(got) == set(expected), where
        for key, agg in expected.items():
            assert all(_same(got[key][name], value) for name, value in agg.items()), f"{where} group {key!r}"


# --- 4. Set operations -------------------------------------------------------------

@pytest.mark.asyncio
async def test_set_operations_match(data):
    gen = Gen(random.Random(2024))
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
            compound = compound.order_by("id")
            result = sorted(result)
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
