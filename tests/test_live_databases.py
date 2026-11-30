"""Integration tests against real MySQL / PostgreSQL servers.

Skipped unless a server URL is provided, e.g.::

    LUNARPHASE_TEST_MYSQL_URL=mysql://root:pass@127.0.0.1:3306/lunarphase_test
    LUNARPHASE_TEST_POSTGRES_URL=postgresql://postgres:pass@127.0.0.1:5432/lunarphase_test

The tests create and drop their own ``lv_*`` tables. CI runs them against
service containers (see the ``databases`` job in .github/workflows/ci.yml).
"""
import asyncio
import os
from datetime import datetime

import pytest
import pytest_asyncio

from lunarphase import (
    BelongsTo,
    BooleanField,
    DateTimeField,
    HasMany,
    IntegerField,
    JSONField,
    Model,
    PrimaryKeyField,
    StringField,
    UnitOfWork,
    create_engine,
)
from lunarphase.migrations.diff import MigrationDiff

SERVERS = [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]

pytestmark = pytest.mark.skipif(
    not SERVERS, reason="set LUNARPHASE_TEST_MYSQL_URL and/or LUNARPHASE_TEST_POSTGRES_URL"
)


class LvAuthor(Model):
    __tablename__ = "lv_authors"
    id = PrimaryKeyField()
    name = StringField(nullable=False)
    meta = JSONField()
    active = BooleanField(default=False)
    joined = DateTimeField()
    posts = HasMany(lambda: LvPost, foreign_key="author_id")


class LvPost(Model):
    __tablename__ = "lv_posts"
    id = PrimaryKeyField()
    title = StringField()
    author_id = IntegerField()
    author = BelongsTo(LvAuthor, foreign_key="author_id")


class LvTag(Model):
    __tablename__ = "lv_tags"
    code = StringField(primary_key=True)
    label = StringField()


class LvAlter(Model):
    __tablename__ = "lv_alter"
    id = PrimaryKeyField()
    qty = IntegerField(nullable=False, default=0)
    note = StringField(nullable=False)


MODELS = [LvAuthor, LvPost, LvTag]
TABLES = ["lv_posts", "lv_authors", "lv_tags", "lv_alter"]


async def _drop_tables(engine):
    for table in TABLES:
        await engine.execute(f"DROP TABLE IF EXISTS {table}")


@pytest_asyncio.fixture(params=SERVERS or [pytest.param(None, id="unconfigured")])
async def db(request):
    engine = create_engine(request.param)
    await _drop_tables(engine)
    upgrade, _ = await MigrationDiff.generate_diff(MODELS)
    for sql in upgrade:  # tables come from the dialect-specific migration DDL
        await engine.execute(sql)
    yield engine
    await _drop_tables(engine)  # conftest disconnects the engine afterwards


class QueryCounter:
    def __init__(self, engine):
        self.count = 0
        original = engine.fetch_all

        async def counting(sql, params=()):
            self.count += 1
            return await original(sql, params)

        engine.fetch_all = counting


@pytest.mark.asyncio
async def test_migration_ddl_matches_live_schema(db):
    upgrade, _ = await MigrationDiff.generate_diff(MODELS)
    assert upgrade == []  # introspection sees every column it just created


@pytest.mark.asyncio
async def test_crud_and_type_roundtrip(db):
    joined = datetime(2026, 11, 30, 10, 15, 0)  # no microseconds: MySQL DATETIME drops them
    author = await LvAuthor.create(name="Ada", meta={"langs": ["py"], "n": 1}, active=True, joined=joined)

    loaded = await LvAuthor.where(id=author.id).first()
    assert loaded.meta == {"langs": ["py"], "n": 1}
    assert loaded.active is True
    assert loaded.joined == joined
    assert await LvAuthor.where(LvAuthor.joined >= datetime(2026, 1, 1)).count() == 1

    loaded.meta["n"] = 2  # in-place JSON mutation must be persisted
    assert await loaded.save() is True
    assert (await LvAuthor.where(id=author.id).first()).meta["n"] == 2

    assert await loaded.delete() is True
    assert await LvAuthor.where(id=author.id).count() == 0


@pytest.mark.asyncio
async def test_explicit_primary_keys(db):
    tag = await LvTag.create(code="py", label="Python")
    assert tag.code == "py"
    assert (await LvTag.where(code="py").first()).label == "Python"
    tag.label = "Py"
    await tag.save()
    assert (await LvTag.where(code="py").first()).label == "Py"

    await LvAuthor.create(id=100, name="Explicit")
    assert (await LvAuthor.where(id=100).first()).name == "Explicit"


@pytest.mark.asyncio
async def test_null_empty_in_and_offset_are_valid_sql(db):
    await LvAuthor.create(name="no meta")
    await LvAuthor.create(name="with meta", meta={"k": 1})

    assert await LvAuthor.where(meta=None).count() == 1
    assert await LvAuthor.where(LvAuthor.meta == None).count() == 1  # noqa: E711
    assert await LvAuthor.where(LvAuthor.meta != None).count() == 1  # noqa: E711
    assert await LvAuthor.where(id__in=[]).all() == []
    assert [a.name for a in await LvAuthor.query().order_by("id").offset(1).all()] == ["with meta"]


@pytest.mark.asyncio
async def test_unit_of_work_commit_is_atomic(db):
    await LvTag.create(code="dup", label="existing")
    uow = UnitOfWork()
    good = LvPost(title="good", author_id=1)
    bad = LvTag(code="dup", label="duplicate key")
    uow.register_new(good)
    uow.register_new(bad)

    with pytest.raises(Exception):
        await uow.commit()
    assert await LvPost.where(title="good").count() == 0
    assert good.id is None

    bad.code = "dup2"
    await uow.commit()
    assert good.id is not None
    assert await LvTag.where(code="dup2").count() == 1


@pytest.mark.asyncio
async def test_relations_batching_and_eager_loading(db):
    authors = []
    for i in range(3):
        author = await LvAuthor.create(name=f"Author {i}")
        for j in range(2):
            await LvPost.create(title=f"Post {i}.{j}", author_id=author.id)
        authors.append(author)

    counter = QueryCounter(db)
    results = await asyncio.gather(*(a.posts for a in authors))
    assert counter.count == 1
    assert [len(r) for r in results] == [2, 2, 2]

    loaded = await LvAuthor.with_relations("posts").all()
    before = counter.count
    for author in loaded:
        assert len(await author.posts) == 2
    assert counter.count == before

    posts = await LvPost.all()
    counter.count = 0
    parents = await asyncio.gather(*(p.author for p in posts))
    assert counter.count == 1
    assert [parent.id for parent in parents] == [p.author_id for p in posts]

    # Sibling loading: a plain sequential loop runs one query per relation
    fresh = await LvAuthor.query().order_by("id").all()
    counter.count = 0
    for author in fresh:
        assert len(await author.posts) == 2
    assert counter.count == 1


@pytest.mark.asyncio
async def test_literal_percent_with_and_without_parameters(db):
    cast = "CAST(? AS SIGNED)" if db.dialect == "mysql" else "CAST(? AS INTEGER)"
    rows = await db.fetch_all("SELECT '100%' AS pct")
    assert rows[0]["pct"] == "100%"
    rows = await db.fetch_all(f"SELECT '100%' AS pct, {cast} AS n", (5,))
    assert rows[0]["pct"] == "100%" and rows[0]["n"] == 5


@pytest.mark.asyncio
async def test_alter_table_migration_runs_on_server(db):
    await db.execute("CREATE TABLE lv_alter (id INTEGER PRIMARY KEY, legacy TEXT)")
    await db.execute("INSERT INTO lv_alter (id, legacy) VALUES (1, 'row')")

    upgrade, downgrade = await MigrationDiff.generate_diff([LvAlter])
    assert [s.split()[3:5] for s in upgrade] == [["ADD", "COLUMN"], ["ADD", "COLUMN"], ["DROP", "COLUMN"]]
    for sql in upgrade:
        await db.execute(sql)
    assert (await MigrationDiff.generate_diff([LvAlter]))[0] == []
    for sql in downgrade:
        await db.execute(sql)


@pytest.mark.asyncio
async def test_phase7_queries_on_server(db):
    from lunarphase import Count, Raw

    authors = await LvAuthor.bulk_create([{"name": n, "active": n != "Cy"} for n in ("Ada", "Bob", "Cy")])
    if db.dialect == "mysql":
        assert all(a.id is None for a in authors)  # MySQL cannot return generated ids
    else:
        assert [a.id for a in authors] == sorted(a.id for a in authors) and authors[0].id is not None
    ids = {a.name: a.id for a in await LvAuthor.all()}
    await LvPost.bulk_create([
        {"title": "a1", "author_id": ids["Ada"]},
        {"title": "a2", "author_id": ids["Ada"]},
        {"title": "b1", "author_id": ids["Bob"]},
    ])

    # OR / NOT
    assert await LvAuthor.where((LvAuthor.name == "Ada") | (LvAuthor.name == "Cy")).count() == 2
    assert await LvAuthor.where(~(LvAuthor.active == True)).count() == 1  # noqa: E712
    assert await LvAuthor.where(name="Ada").or_where(name="Bob").count() == 2

    # Aggregates and grouping (drivers may return Decimal for SUM/AVG)
    rows = await (
        LvPost.query().group_by(LvPost.author_id).having(Count() > 1).values(LvPost.author_id, Count())
    )
    assert [(r["author_id"], int(r["count"])) for r in rows] == [(ids["Ada"], 2)]
    assert int(await LvPost.query().sum(LvPost.author_id)) == 2 * ids["Ada"] + ids["Bob"]
    assert await LvPost.query().group_by("author_id").count() == 2
    assert await LvAuthor.query().select("active").distinct().count() == 2

    # Subquery, raw condition, raw query
    with_posts = LvAuthor.where(LvAuthor.id.in_(LvPost.query().select(LvPost.author_id)))
    assert sorted(a.name for a in await with_posts.all()) == ["Ada", "Bob"]
    assert await LvAuthor.where(Raw("lower(name) = ?", "cy")).count() == 1
    raw_rows = await LvAuthor.raw("SELECT * FROM lv_authors WHERE name = ?", ["Bob"])
    assert [r.id for r in raw_rows] == [ids["Bob"]]

    # Bulk update / delete return affected row counts on every driver
    assert await LvPost.where(author_id=ids["Ada"]).update(title="ada post") == 2
    assert await LvPost.where(title="ada post").count() == 2
    assert await LvPost.where(LvPost.author_id == ids["Bob"]).delete() == 1
    assert await LvPost.query().count() == 2
