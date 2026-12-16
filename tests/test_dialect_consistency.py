"""Edge cases of the cross-dialect options (see docs/en/database-differences.md).

Runs on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set.
Where databases still differ by design (plain like() / == case and accent
rules, Unicode case folding on SQLite), the expected result is spelled out
per dialect so the documentation stays true.
"""
import os

import pytest
import pytest_asyncio

from lunarphase import FloatField, IntegerField, JSONField, Model, StringField, create_engine, get_engine
from lunarphase.migrations.diff import MigrationDiff


class DcItem(Model):
    __tablename__ = "dc_items"
    name = StringField()
    n = IntegerField()
    m = IntegerField()
    ratio = FloatField()
    data = JSONField()


ENGINES = [pytest.param("sqlite:///:memory:", id="sqlite")] + [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]


@pytest_asyncio.fixture(params=ENGINES)
async def engine(request):
    engine = create_engine(request.param)
    await engine.execute("DROP TABLE IF EXISTS dc_items")
    for sql in (await MigrationDiff.generate_diff([DcItem]))[0]:
        await engine.execute(sql)
    yield engine
    await engine.execute("DROP TABLE IF EXISTS dc_items")


async def names(query):
    return sorted(item.name for item in await query.all())


@pytest.mark.asyncio
async def test_like_wildcards_metacharacters_and_escapes(engine):
    for name in ["a*b", "axb", "a?b", "a[b]", "a%b", "a_b", "AXB", None]:
        await DcItem.create(name=name, data={"name": name})
    name = DcItem.name

    # SQLite's case-sensitive form is a GLOB: its own wildcards must stay literal.
    assert await names(DcItem.where(name.like("a*b", case_sensitive=True))) == ["a*b"]
    assert await names(DcItem.where(name.like("a?b", case_sensitive=True))) == ["a?b"]
    assert await names(DcItem.where(name.like("a[b]", case_sensitive=True))) == ["a[b]"]
    assert await names(DcItem.where(name.like("a_b", case_sensitive=True))) == ["a%b", "a*b", "a?b", "a_b", "axb"]
    assert await names(DcItem.where(name.ilike("a_b"))) == ["AXB", "a%b", "a*b", "a?b", "a_b", "axb"]
    assert await names(DcItem.where(name.not_ilike("a_b"))) == ["a[b]"]  # NULL matches neither

    # Backslash escapes a wildcard on every database.
    assert await names(DcItem.where(name.like("a\\%b", case_sensitive=True))) == ["a%b"]
    assert await names(DcItem.where(name.ilike("A\\_B"))) == ["a_b"]
    assert await names(DcItem.where(name.not_like("a\\_b", case_sensitive=False))) == [
        "AXB", "a%b", "a*b", "a?b", "a[b]", "axb"]

    # The same on a JSON path's text.
    path = DcItem.data["name"]
    assert await names(DcItem.where(path.like("a?b", case_sensitive=True))) == ["a?b"]
    assert await names(DcItem.where(path.ilike("axb"))) == ["AXB", "axb"]
    assert await names(DcItem.where(path.lower() == "axb")) == ["AXB", "axb"]


@pytest.mark.asyncio
async def test_like_argument_errors(engine):
    with pytest.raises(ValueError, match="escape character"):
        DcItem.where(DcItem.name.ilike("ends with \\"))
    with pytest.raises(TypeError, match="string pattern"):
        DcItem.where(DcItem.name.like(5, case_sensitive=True))
    with pytest.raises(TypeError, match="case_sensitive"):
        DcItem.name.like("x", case_sensitive="yes")
    with pytest.raises(ValueError, match="nulls"):
        DcItem.query().order_by("n", nulls="middle")
    with pytest.raises(ValueError, match="nulls"):
        DcItem.where(DcItem.n > 0).union(DcItem.query()).order_by("n", nulls="sometimes")


@pytest.mark.asyncio
async def test_accents_and_unicode_case_rules(engine):
    dialect = get_engine().dialect
    for name in ["café", "ÉCOLE", "Cafe"]:
        await DcItem.create(name=name)
    name = DcItem.name

    # ilike() and case_sensitive= fold case only: accents always count.
    assert await names(DcItem.where(name.ilike("cafe"))) == ["Cafe"]
    assert await names(DcItem.where(name.like("cafe", case_sensitive=True))) == []
    # Plain like() and == follow the database: MySQL's default collation
    # ignores case and accents, PostgreSQL respects both, SQLite's LIKE
    # ignores ASCII case only and its = respects case.
    expected_like = {"mysql": ["Cafe", "café"], "postgres": [], "sqlite": ["Cafe"]}[dialect]
    assert await names(DcItem.where(name.like("cafe"))) == expected_like
    expected_eq = {"mysql": ["Cafe", "café"], "postgres": [], "sqlite": []}[dialect]
    assert await names(DcItem.where(name == "cafe")) == expected_eq
    # SQLite folds ASCII letters only (unless built with ICU).
    expected_unicode = [] if dialect == "sqlite" else ["ÉCOLE"]
    assert await names(DcItem.where(name.ilike("école"))) == expected_unicode
    assert await names(DcItem.where(name.lower() == "école")) == expected_unicode


@pytest.mark.asyncio
async def test_division_in_updates_conditions_and_ordering(engine):
    rows = [("a", 7, 2), ("b", 1, 0), ("c", None, 3), ("d", -3, 4), ("e", 5, None), ("f", 6, 4)]
    for name, n, m in rows:
        await DcItem.create(name=name, n=n, m=m)

    assert await DcItem.query().update(ratio=DcItem.n / DcItem.m) == len(rows)
    got = {r["name"]: r["ratio"] for r in await DcItem.query().values("name", "ratio")}
    assert got == {"a": 3.5, "b": None, "c": None, "d": -0.75, "e": None, "f": 1.5}
    assert all(isinstance(v, float) for v in got.values() if v is not None)

    assert await names(DcItem.where(DcItem.n / 2 == 3.5)) == ["a"]
    assert await names(DcItem.where(DcItem.n / 0 == 0)) == []  # NULL, not an error
    assert await names(DcItem.where((DcItem.n / DcItem.m).is_null())) == ["b", "c", "e"]

    ordered = DcItem.query().order_by(DcItem.n / DcItem.m, "desc", nulls="first").order_by("id")
    assert [i.name for i in await ordered.all()] == ["b", "c", "e", "a", "f", "d"]
    ordered = DcItem.query().order_by(DcItem.n / DcItem.m, "asc", nulls="last").order_by("id")
    assert [i.name for i in await ordered.all()] == ["d", "f", "a", "b", "c", "e"]


@pytest.mark.asyncio
async def test_nulls_ordering_with_bound_parameters(engine):
    # The emulation on SQLite / MySQL repeats the expression, so its
    # parameters must be bound twice and after the WHERE parameters.
    for name, n in [("a", 3), ("b", None), ("c", -1), ("d", 10), ("e", None)]:
        await DcItem.create(name=name, n=n)
    q = DcItem.where(DcItem.n.is_null() | (DcItem.n < 5)).order_by(DcItem.n * -2, "asc", nulls="last").order_by("id")
    assert [i.name for i in await q.all()] == ["a", "c", "b", "e"]
    q = DcItem.where(DcItem.name != "x").order_by(DcItem.n - 100, "desc", nulls="first").order_by("id")
    assert [i.name for i in await q.all()] == ["b", "e", "d", "a", "c"]

    # The Model.order_by() shortcut takes nulls= too.
    assert [i.name for i in await DcItem.order_by("n", "desc", nulls="last").order_by("id").all()] == [
        "d", "a", "c", "b", "e"]

    compound = DcItem.where(DcItem.n > 0).union(DcItem.where(DcItem.n.is_null()))
    for nulls, expected in (("first", ["b", "e", "a", "d"]), ("last", ["a", "d", "b", "e"])):
        assert [i.name for i in await compound.order_by("n", nulls=nulls).order_by("id").all()] == expected
