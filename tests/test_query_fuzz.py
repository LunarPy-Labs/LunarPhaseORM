"""Differential fuzzing of the query compiler.

Random condition trees (AND / OR / NOT, IN, BETWEEN, LIKE, NULL checks,
column-to-column comparisons, arithmetic) run against the database and
against a Python evaluator implementing SQL's three-valued logic. Any
difference points at a compilation bug (parenthesization, precedence,
NULL handling, parameter order).

Runs on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set.
"""
import operator
import os
import random
import re

import pytest
import pytest_asyncio

from lunarphase import IntegerField, Model, StringField, create_engine, and_, not_, or_
from lunarphase.migrations.diff import MigrationDiff

SEED_COUNT = 300


class FzItem(Model):
    __tablename__ = "fz_items"
    a = IntegerField()
    b = IntegerField()
    s = StringField()


ENGINES = [pytest.param("sqlite:///:memory:", id="sqlite")] + [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]

WORDS = ["apple", "banana", "cherry", "date", "fig", "grape", "kiwi", "lemon"]  # lowercase: collation-neutral


def make_rows(rng):
    rows = []
    for _ in range(60):
        rows.append({
            "a": rng.choice([None, -3, -2, -1, 0, 1, 2, 3]),
            "b": rng.choice([None, -2, 0, 1, 2, 4]),
            "s": rng.choice([None] + WORDS),
        })
    return rows


# --- SQL three-valued logic in Python ---------------------------------------
_CMP = {"=": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def _and(values):
    if any(v is False for v in values):
        return False
    if any(v is None for v in values):
        return None
    return True


def _or(values):
    if any(v is True for v in values):
        return True
    if any(v is None for v in values):
        return None
    return False


def _like(value, pattern):
    regex = "^" + "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in pattern) + "$"
    return re.match(regex, value, re.DOTALL) is not None


class Gen:
    """Builds a random condition and the matching Python predicate."""

    def __init__(self, rng):
        self.rng = rng

    def leaf(self):
        r = self.rng
        kind = r.choice(["cmp", "cmp", "null", "in", "between", "like", "col", "arith", "kw"])
        if kind == "cmp":
            field, value = r.choice([("a", r.randint(-3, 3)), ("b", r.randint(-2, 4)), ("s", r.choice(WORDS))])
            op = r.choice(list(_CMP))
            col = getattr(FzItem, field)
            cond = {"=": col == value, "!=": col != value, "<": col < value, "<=": col <= value,
                    ">": col > value, ">=": col >= value}[op]
            return cond, lambda row: None if row[field] is None else _CMP[op](row[field], value)
        if kind == "null":
            field, negate = r.choice("abs"), r.random() < 0.5
            col = getattr(FzItem, field)
            cond = (col != None) if negate else (col == None)  # noqa: E711
            return cond, lambda row: (row[field] is not None) if negate else (row[field] is None)
        if kind == "in":
            values = r.sample([-3, -1, 0, 2, 3], r.randint(0, 3))
            negate = r.random() < 0.4
            cond = FzItem.a.not_in(values) if negate else FzItem.a.in_(values)

            def pred(row):
                if not values:
                    return negate  # IN () is false, NOT IN () is true
                if row["a"] is None:
                    return None
                return (row["a"] not in values) if negate else (row["a"] in values)
            return cond, pred
        if kind == "between":
            lo = r.randint(-3, 2)
            hi = lo + r.randint(0, 3)
            return FzItem.b.between(lo, hi), lambda row: None if row["b"] is None else lo <= row["b"] <= hi
        if kind == "like":
            pattern = r.choice(["a%", "%e", "%an%", "_i%", "%", "k_wi", "%rr%"])
            negate = r.random() < 0.3
            cond = FzItem.s.not_like(pattern) if negate else FzItem.s.like(pattern)
            return cond, lambda row: None if row["s"] is None else (_like(row["s"], pattern) != negate)
        if kind == "col":
            op = r.choice(list(_CMP))
            cond = {"=": FzItem.a == FzItem.b, "!=": FzItem.a != FzItem.b, "<": FzItem.a < FzItem.b,
                    "<=": FzItem.a <= FzItem.b, ">": FzItem.a > FzItem.b, ">=": FzItem.a >= FzItem.b}[op]
            return cond, lambda row: None if row["a"] is None or row["b"] is None else _CMP[op](row["a"], row["b"])
        if kind == "arith":
            k = r.randint(-2, 2)
            return (FzItem.a + k > FzItem.b), (
                lambda row: None if row["a"] is None or row["b"] is None else row["a"] + k > row["b"]
            )
        # keyword condition (None compiles to IS NULL)
        value = r.choice([None, r.randint(-3, 3)])
        return ("kw", {"a": value}), lambda row: (row["a"] is None) if value is None else (
            None if row["a"] is None else row["a"] == value)

    def tree(self, depth=0):
        r = self.rng
        if depth >= 3 or r.random() < 0.35:
            cond, pred = self.leaf()
            if isinstance(cond, tuple):  # keyword conditions are only usable at the top level
                cond, pred = self.leaf_expr()
            return cond, pred
        kind = r.choice(["and", "or", "not", "and_fn", "or_fn"])
        if kind == "not":
            cond, pred = self.tree(depth + 1)
            return ~cond if r.random() < 0.5 else not_(cond), (lambda row: None if pred(row) is None else not pred(row))
        parts = [self.tree(depth + 1) for _ in range(r.randint(2, 3))]
        conds = [c for c, _ in parts]
        preds = [p for _, p in parts]
        if kind in ("and", "and_fn"):
            combined = and_(*conds) if kind == "and_fn" else _fold(conds, operator.and_)
            return combined, lambda row: _and([p(row) for p in preds])
        combined = or_(*conds) if kind == "or_fn" else _fold(conds, operator.or_)
        return combined, lambda row: _or([p(row) for p in preds])

    def leaf_expr(self):
        while True:
            cond, pred = self.leaf()
            if not isinstance(cond, tuple):
                return cond, pred


def _fold(conds, op):
    result = conds[0]
    for cond in conds[1:]:
        result = op(result, cond)
    return result


@pytest_asyncio.fixture(params=ENGINES)
async def loaded(request):
    engine = create_engine(request.param)
    await engine.execute("DROP TABLE IF EXISTS fz_items")
    for sql in (await MigrationDiff.generate_diff([FzItem]))[0]:
        await engine.execute(sql)
    rng = random.Random(1234)
    rows = make_rows(rng)
    created = await FzItem.bulk_create([dict(r) for r in rows])
    ids = [c.id for c in created] if created[0].id is not None else [r.id for r in await FzItem.query().order_by("id").all()]
    data = [dict(r, id=i) for r, i in zip(rows, ids)]
    yield data
    await engine.execute("DROP TABLE IF EXISTS fz_items")


@pytest.mark.asyncio
async def test_random_conditions_match_sql_semantics(loaded):
    gen = Gen(random.Random(42))
    for case in range(SEED_COUNT):
        cond, pred = gen.tree()
        query = FzItem.where(cond)
        if gen.rng.random() < 0.3:  # also exercise or_where / keyword conditions
            extra_cond, extra_pred = gen.leaf()
            if isinstance(extra_cond, tuple):
                query = query.or_where(**extra_cond[1])
            else:
                query = query.or_where(extra_cond)
            base_pred = pred
            pred = lambda row, p=base_pred, e=extra_pred: _or([p(row), e(row)])  # noqa: E731
        expected = sorted(row["id"] for row in loaded if pred(row) is True)
        got = sorted(item.id for item in await query.all())
        assert got == expected, f"case {case}: {query._compile_sql()}"
        assert await query.count() == len(expected), f"case {case}: count"
