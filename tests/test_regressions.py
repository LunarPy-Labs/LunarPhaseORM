"""Regression tests for the critical and medium bugs fixed after the v0.1.4 audit.

Tests that exercise an implementation detail shared by the Rust extension and
the Python fallback run once per implementation.
"""
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
from contextlib import asynccontextmanager
from datetime import datetime
from unittest.mock import patch

import pytest
import pytest_asyncio

import lunarphase.core.state as state_module
import lunarphase.migrations.diff as diff_module
from lunarphase import (
    BelongsTo,
    BooleanField,
    DateTimeField,
    HasMany,
    HasOne,
    IntegerField,
    JSONField,
    Model,
    PrimaryKeyField,
    StringField,
    UnitOfWork,
    create_engine,
    get_engine,
    set_engine,
)
from lunarphase.cli.main import run_cli
from lunarphase.core.state import _PyStateTracker as PyStateTracker
from lunarphase.db.engine import MySQLEngine, PostgresEngine, SQLiteEngine, _to_mysql_paramstyle
from lunarphase.migrations.diff import MigrationDiff
from lunarphase.migrations.schema import SchemaExtractor
from lunarphase.query.batcher import DeferredAutoBatcher


# ---------------------------------------------------------------------------
# Models (rg_ prefix keeps tables apart from other test modules)
# ---------------------------------------------------------------------------

class RgAuthor(Model):
    __tablename__ = "rg_authors"
    id = PrimaryKeyField()
    name = StringField()
    posts = HasMany(lambda: RgPost, foreign_key="author_id")
    profile = HasOne(lambda: RgProfile, foreign_key="author_id")


class RgPost(Model):
    __tablename__ = "rg_posts"
    id = PrimaryKeyField()
    title = StringField()
    author_id = IntegerField()
    author = BelongsTo(RgAuthor, foreign_key="author_id")


class RgProfile(Model):
    __tablename__ = "rg_profiles"
    id = PrimaryKeyField()
    bio = StringField()
    author_id = IntegerField()


class RgTag(Model):
    __tablename__ = "rg_tags"
    code = StringField(primary_key=True)
    label = StringField()


class RgEvent(Model):
    __tablename__ = "rg_events"
    id = PrimaryKeyField()
    meta = JSONField()
    active = BooleanField(default=False)
    at = DateTimeField()


class RgDefaults(Model):
    __tablename__ = "rg_defaults"
    tags = JSONField(default=[])
    stamp = DateTimeField(default=lambda: datetime(2026, 1, 1))


class RgWide(Model):
    __tablename__ = "rg_wide"
    id = PrimaryKeyField()
    a = StringField()
    b = StringField()
    c = StringField()
    d = StringField()
    e = StringField()
    qty = IntegerField(nullable=False, default=0)
    note = StringField(nullable=False)


class RgCode(Model):
    __tablename__ = "rg_codes"
    code = StringField(primary_key=True)
    label = StringField()


class RgAlter(Model):
    __tablename__ = "rg_alter"
    id = PrimaryKeyField()
    qty = IntegerField(nullable=False, default=0)
    note = StringField(nullable=False)


class RgBaseUser(Model):
    __tablename__ = "rg_base_users"
    user_id = PrimaryKeyField()
    name = StringField()


class RgChildUser(RgBaseUser):
    __tablename__ = "rg_child_users"


SCHEMA = [
    "CREATE TABLE rg_authors (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(255))",
    "CREATE TABLE rg_posts (id INTEGER PRIMARY KEY AUTOINCREMENT, title VARCHAR(255), author_id INTEGER)",
    "CREATE TABLE rg_profiles (id INTEGER PRIMARY KEY AUTOINCREMENT, bio VARCHAR(255), author_id INTEGER)",
    "CREATE TABLE rg_tags (code VARCHAR(50) PRIMARY KEY, label VARCHAR(255))",
    "CREATE TABLE rg_events (id INTEGER PRIMARY KEY AUTOINCREMENT, meta JSON, active BOOLEAN, at DATETIME)",
]

TRACKERS = [pytest.param(PyStateTracker, id="python")]
if state_module._RustStateTracker is not None:
    TRACKERS.append(pytest.param(state_module._RustStateTracker, id="rust"))

DIFF_MODES = [pytest.param(False, id="python")]
if diff_module.RustSchemaDiffEngine is not None:
    DIFF_MODES.append(pytest.param(True, id="rust"))


@pytest_asyncio.fixture
async def engine():
    eng = create_engine("sqlite:///:memory:")
    for ddl in SCHEMA:
        await eng.execute(ddl)
    return eng  # conftest disconnects it


@pytest_asyncio.fixture
async def authors(engine):
    result = []
    for i in range(3):
        author = await RgAuthor.create(name=f"Author {i}")
        for j in range(2):
            await RgPost.create(title=f"Post {i}.{j}", author_id=author.id)
        await RgProfile.create(bio=f"Bio {i}", author_id=author.id)
        result.append(author)
    return result


class QueryCounter:
    """Counts SELECTs issued through engine.fetch_all / engine.fetch_rows."""

    def __init__(self, engine):
        self.count = 0
        for method in ("fetch_all", "fetch_rows"):
            original = getattr(engine, method)

            async def counting(sql, params=(), _original=original):
                self.count += 1
                return await _original(sql, params)

            setattr(engine, method, counting)


# ---------------------------------------------------------------------------
# Critical 1: interpreter hang on exit
# ---------------------------------------------------------------------------

def test_process_exits_without_explicit_disconnect():
    code = textwrap.dedent(
        """
        import asyncio
        from lunarphase import create_engine

        async def main():
            engine = create_engine("sqlite:///:memory:")
            await engine.execute("CREATE TABLE t (id INTEGER)")

        asyncio.run(main())
        print("done")
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    assert "done" in result.stdout


@pytest.mark.asyncio
async def test_engine_is_an_async_context_manager():
    async with create_engine("sqlite:///:memory:") as eng:
        assert eng._conn is not None
    assert eng._conn is None


# ---------------------------------------------------------------------------
# Critical 2: INSERT with an explicit primary key was silently skipped
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_insert_with_explicit_primary_key(engine):
    tag = await RgTag.create(code="py", label="Python")
    assert tag.code == "py"  # not overwritten by SQLite's rowid
    assert await engine.fetch_all("SELECT * FROM rg_tags") == [{"code": "py", "label": "Python"}]

    tag.label = "Py"
    assert await tag.save() is True
    assert (await RgTag.where(code="py").first()).label == "Py"

    author = await RgAuthor.create(id=42, name="Explicit")
    assert (await RgAuthor.where(id=42).first()).name == "Explicit"

    assert await author.delete() is True
    assert await author.delete() is False
    await author.save()  # re-inserts the deleted row
    assert await RgAuthor.where(id=42).count() == 1


# ---------------------------------------------------------------------------
# Critical 3 + 4: eager loading cache and auto-batching
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_eager_loading_avoids_per_row_queries(engine, authors):
    counter = QueryCounter(engine)
    loaded = await RgAuthor.with_relations("posts", "profile").all()
    assert counter.count == 3  # authors, posts, profiles

    for author in loaded:
        posts = await author.posts
        profile = await author.profile
        assert [p.author_id for p in posts] == [author.id, author.id]
        assert profile.author_id == author.id
    assert counter.count == 3

    posts = await RgPost.query().with_relations("author").all()
    before = counter.count
    for post in posts:
        assert (await post.author).id == post.author_id
    assert counter.count == before


@pytest.mark.asyncio
async def test_concurrent_relation_access_is_batched(engine, authors):
    counter = QueryCounter(engine)
    results = await asyncio.gather(*(a.posts for a in authors))
    assert counter.count == 1
    assert [len(r) for r in results] == [2, 2, 2]

    posts = await RgPost.all()
    counter.count = 0
    parents = await asyncio.gather(*(p.author for p in posts))
    assert counter.count == 1
    assert [parent.id for parent in parents] == [p.author_id for p in posts]


def test_with_relations_rejects_unknown_relation():
    with pytest.raises(ValueError, match="no relation"):
        RgAuthor.with_relations("comments")


@pytest.mark.asyncio
async def test_batcher_does_not_cache_results_forever():
    calls = []

    async def fetch(keys):
        calls.append(list(keys))
        return {k: len(calls) for k in keys}

    batcher = DeferredAutoBatcher(fetch)
    assert await batcher.load(1) == 1
    assert await batcher.load(1) == 2  # fresh fetch, not a stale cached future


def test_batcher_works_across_event_loops():
    async def fetch(keys):
        return {k: k * 10 for k in keys}

    batcher = DeferredAutoBatcher(fetch)
    assert asyncio.run(batcher.load(1)) == 10
    assert asyncio.run(batcher.load(2)) == 20


# ---------------------------------------------------------------------------
# Critical 5: JSON / boolean / datetime conversion
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_field_type_conversion_roundtrip(engine):
    at = datetime(2026, 11, 30, 10, 15, 0)
    event = await RgEvent.create(meta={"tags": ["a"], "n": 1}, active=True, at=at)

    raw = await engine.fetch_one("SELECT meta, active, at FROM rg_events")
    assert json.loads(raw["meta"]) == {"tags": ["a"], "n": 1}
    assert raw["at"] == "2026-11-30 10:15:00"

    loaded = await RgEvent.where(id=event.id).first()
    assert loaded.meta == {"tags": ["a"], "n": 1}
    assert loaded.active is True
    assert loaded.at == at
    assert await RgEvent.where(RgEvent.at >= datetime(2026, 1, 1)).count() == 1

    loaded.meta["n"] = 2  # in-place mutation must be saved
    assert loaded.is_dirty
    await loaded.save()
    assert (await RgEvent.where(id=event.id).first()).meta["n"] == 2


# ---------------------------------------------------------------------------
# Critical 6: dirty tracking (Rust and Python must agree)
# ---------------------------------------------------------------------------

@pytest.mark.filterwarnings("ignore:StateTracker is deprecated:DeprecationWarning")
@pytest.mark.parametrize("tracker_cls", TRACKERS)
def test_tracker_detects_mutation_and_type_change(tracker_cls):
    t = tracker_cls()
    t.set_initial_state({"meta": {"k": 1}, "n": 26, "s": "x"})
    assert not t.is_dirty()

    t.get_field("meta")["k"] = 2
    assert t.dirty_fields() == ["meta"]
    t.hydrate_snapshot()
    assert not t.is_dirty()

    t.set_field("n", "26")
    assert t.dirty_fields() == ["n"]
    t.set_field("n", 26)
    assert not t.is_dirty()

    t.set_field("new", 1)
    assert t.dirty_fields() == ["new"]


@pytest.mark.filterwarnings("ignore:StateTracker is deprecated:DeprecationWarning")
@pytest.mark.parametrize("tracker_cls", TRACKERS)
def test_tracker_snapshot_restore_revert_and_order(tracker_cls):
    t = tracker_cls()
    t.set_initial_state({"a": 1, "b": [1]})
    saved = t.get_snapshot_dict()

    t.set_field("a", 2)
    t.hydrate_snapshot()
    t.restore_snapshot(saved)
    assert t.dirty_fields() == ["a"]
    t.revert_changes()
    assert t.get_field("a") == 1 and not t.is_dirty()

    t.get_field("b").append(2)
    t.revert_changes()
    assert t.get_field("b") == [1]

    t.set_initial_state({"z": 1, "a": 1, "m": 1})
    for key in ("m", "a", "z"):
        t.set_field(key, 2)
    assert t.dirty_fields() == ["z", "a", "m"]  # declaration order, stable SQL


# ---------------------------------------------------------------------------
# Critical 7: Unit of Work atomicity, identity map, rollback
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_unit_of_work_commit_is_atomic(engine):
    await RgTag.create(code="dup", label="existing")
    uow = UnitOfWork()
    good = RgPost(title="good", author_id=1)
    bad = RgTag(code="dup", label="duplicate key")
    uow.register_new(good)
    uow.register_new(bad)

    with pytest.raises(Exception):
        await uow.commit()
    assert await RgPost.where(title="good").count() == 0
    assert good.id is None and not good._persisted  # in-memory state restored

    bad.code = "dup2"
    await uow.commit()  # registrations are kept, so the retry succeeds
    assert good.id is not None
    assert await RgTag.where(code="dup2").count() == 1


@pytest.mark.asyncio
async def test_unit_of_work_identity_map_and_auto_save(engine, authors):
    uow = UnitOfWork()
    async with uow.begin():
        a1 = await RgAuthor.where(id=authors[0].id).first()
        a2 = await RgAuthor.where(RgAuthor.name == "Author 0").first()
        assert a1 is a2
        a1.name = "Renamed"

    fresh = await RgAuthor.where(id=authors[0].id).first()
    assert fresh.name == "Renamed"
    assert fresh is not a1  # no identity map outside a session


@pytest.mark.asyncio
async def test_unit_of_work_rollback_reverts_changes(engine, authors):
    uow = UnitOfWork()
    with pytest.raises(RuntimeError):
        async with uow.begin():
            author = await RgAuthor.where(id=authors[0].id).first()
            author.name = "Changed"
            raise RuntimeError("boom")
    assert author.name == "Author 0" and not author.is_dirty
    assert (await RgAuthor.where(id=authors[0].id).first()).name == "Author 0"


@pytest.mark.asyncio
async def test_transaction_is_isolated_from_other_tasks(engine):
    started = asyncio.Event()
    release = asyncio.Event()

    async def in_transaction():
        async with engine.transaction():
            await engine.execute("INSERT INTO rg_tags (code, label) VALUES ('t1', 'x')")
            started.set()
            await release.wait()
            raise RuntimeError("roll back")

    async def outside():
        await started.wait()
        await engine.execute("INSERT INTO rg_tags (code, label) VALUES ('t2', 'y')")

    tx_task = asyncio.create_task(in_transaction())
    other_task = asyncio.create_task(outside())
    await started.wait()
    await asyncio.sleep(0.05)
    assert not other_task.done()  # waits for the open transaction
    release.set()
    with pytest.raises(RuntimeError):
        await tx_task
    await other_task
    rows = await engine.fetch_all("SELECT code FROM rg_tags ORDER BY code")
    assert [r["code"] for r in rows] == ["t2"]


# ---------------------------------------------------------------------------
# Critical 8: CLI migrations
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cli_make_migration_migrate_and_status(tmp_path, monkeypatch, capsys):
    (tmp_path / "rg_cli_models.py").write_text(textwrap.dedent(
        """
        from lunarphase import Model, StringField, IntegerField

        class Base(Model):
            __abstract__ = True
            created = StringField()

        class CliWidget(Base):
            __tablename__ = "cli_widgets"
            name = StringField(nullable=False)
            qty = IntegerField(default=0)
        """
    ))
    monkeypatch.syspath_prepend(str(tmp_path))
    url = f"sqlite:///{tmp_path / 'cli.db'}"
    mig_dir = str(tmp_path / "migs")
    common = ["-d", url, "--migrations-dir", mig_dir]

    assert await run_cli(["make:migration", "create widgets", "--models", "rg_cli_models", *common]) == 0
    files = os.listdir(mig_dir)
    assert len(files) == 1 and files[0].endswith("_create_widgets.py")

    assert await run_cli(["status", *common]) == 0
    assert "(pending)" in capsys.readouterr().out
    assert await run_cli(["migrate", *common]) == 0
    assert await run_cli(["status", *common]) == 0
    assert "[X]" in capsys.readouterr().out

    eng = create_engine(url)
    cols = await eng.fetch_all("PRAGMA table_info(cli_widgets)")
    assert [c["name"] for c in cols] == ["id", "created", "name", "qty"]
    tables = {r["name"] for r in await eng.fetch_all("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "bases" not in tables  # abstract models get no table


@pytest.mark.asyncio
async def test_cli_reports_missing_configuration(monkeypatch, capsys):
    monkeypatch.delenv("LUNARPHASE_DATABASE_URL", raising=False)
    monkeypatch.delenv("LUNARPHASE_MODELS", raising=False)
    assert await run_cli(["status"]) == 2
    assert "no database configured" in capsys.readouterr().err

    assert await run_cli(["make:migration", "x", "-d", "sqlite:///:memory:"]) == 2
    assert "no models given" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Medium: query builder
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_query_builder_is_immutable(engine, authors):
    q = RgAuthor.where(RgAuthor.id > 0)
    assert await q.first() is not None
    assert len(await q.all()) == 3
    q.order_by("name", "desc")
    assert q._order_bys == []


def test_query_builder_rejects_unsafe_input():
    with pytest.raises(ValueError):
        RgAuthor.query().order_by("name", "asc; DROP TABLE rg_authors")
    with pytest.raises(ValueError):
        RgAuthor.query().order_by("name; DROP TABLE rg_authors")
    with pytest.raises(TypeError):
        RgAuthor.query().limit("1; DROP TABLE rg_authors")
    with pytest.raises(ValueError):
        RgAuthor.query().offset(-1)
    with pytest.raises(ValueError):
        RgAuthor.where(**{"name = 1 OR 1": 1})
    with pytest.raises(ValueError):
        RgAuthor.select("id; DROP TABLE rg_authors")
    with pytest.raises(ValueError):
        RgAuthor.query().join(RgPost, on="rg_posts.author_id = rg_authors.id", join_type="EVIL")
    with pytest.raises(TypeError):
        RgAuthor.where("1 = 1")


@pytest.mark.asyncio
async def test_null_in_and_offset_compile_to_valid_sql(engine):
    sql, params = RgAuthor.where(name=None)._compile_sql()
    assert sql.endswith("WHERE rg_authors.name IS NULL") and params == []
    sql, params = RgAuthor.where(RgAuthor.name == None)._compile_sql()  # noqa: E711
    assert "IS NULL" in sql and "IS ?" not in sql
    sql, _ = RgAuthor.where(RgAuthor.name != None)._compile_sql()  # noqa: E711
    assert "IS NOT NULL" in sql

    sql, params = RgAuthor.where(id__in=[])._compile_sql()
    assert "IN ()" not in sql and params == []
    assert await RgAuthor.where(id__in=[]).all() == []

    await RgAuthor.create(name=None)
    await RgAuthor.create(name="x")
    assert await RgAuthor.where(name=None).count() == 1

    sql, _ = RgAuthor.query().offset(1)._compile_sql()
    assert "LIMIT -1 OFFSET 1" in sql
    assert len(await RgAuthor.query().order_by("id").offset(1).all()) == 1

    sql, _ = RgAuthor.query().join(RgPost, on="rg_posts.author_id = rg_authors.id")._compile_sql()
    assert sql.startswith("SELECT rg_authors.* FROM rg_authors INNER JOIN rg_posts")


# ---------------------------------------------------------------------------
# Medium: migration diff
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("use_rust", DIFF_MODES)
async def test_migration_create_table_is_deterministic(engine, use_rust):
    with patch.object(diff_module, "HAS_RUST_DIFF", use_rust):
        outputs = {tuple((await MigrationDiff.generate_diff([RgWide]))[0]) for _ in range(10)}
    assert outputs == {(
        "CREATE TABLE IF NOT EXISTS rg_wide (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "a VARCHAR(255), b VARCHAR(255), c VARCHAR(255), d VARCHAR(255), e VARCHAR(255), "
        "qty INTEGER NOT NULL DEFAULT 0, note VARCHAR(255) NOT NULL);",
    )}


@pytest.mark.asyncio
@pytest.mark.parametrize("use_rust", DIFF_MODES)
async def test_migration_string_pk_and_alter_table(engine, use_rust):
    with patch.object(diff_module, "HAS_RUST_DIFF", use_rust):
        up, _ = await MigrationDiff.generate_diff([RgCode])
        assert up == ["CREATE TABLE IF NOT EXISTS rg_codes (code VARCHAR(255) PRIMARY KEY NOT NULL, label VARCHAR(255));"]

        await engine.execute("CREATE TABLE rg_alter (id INTEGER PRIMARY KEY AUTOINCREMENT, legacy TEXT)")
        up, down = await MigrationDiff.generate_diff([RgAlter])

    assert up == [
        "ALTER TABLE rg_alter ADD COLUMN qty INTEGER NOT NULL DEFAULT 0;",
        "ALTER TABLE rg_alter ADD COLUMN note VARCHAR(255);",
        "ALTER TABLE rg_alter DROP COLUMN legacy;",
    ]
    assert down == [
        "ALTER TABLE rg_alter ADD COLUMN legacy TEXT;",
        "ALTER TABLE rg_alter DROP COLUMN note;",
        "ALTER TABLE rg_alter DROP COLUMN qty;",
    ]
    await engine.execute("INSERT INTO rg_alter (legacy) VALUES ('row')")
    statements = up + down
    if sqlite3.sqlite_version_info < (3, 35):  # DROP COLUMN needs SQLite 3.35+
        statements = [s for s in up if "DROP COLUMN" not in s]
    for sql in statements:  # generated statements run on a non-empty table
        await engine.execute(sql)


def test_postgres_column_types_and_defaults():
    fields = SchemaExtractor.extract_from_model(RgEvent, "postgres")["fields"]
    assert fields["id"]["column_ddl"] == "id SERIAL PRIMARY KEY"
    assert fields["at"]["column_ddl"] == "at TIMESTAMP"
    assert fields["active"]["column_ddl"] == "active BOOLEAN DEFAULT FALSE"
    assert fields["meta"]["column_ddl"] == "meta JSONB"  # json has no equality operator (UNION, DISTINCT)


# ---------------------------------------------------------------------------
# Medium: model definition
# ---------------------------------------------------------------------------

def test_inheritance_keeps_custom_pk_and_separate_descriptors():
    assert list(RgChildUser._fields) == ["user_id", "name"]
    assert RgChildUser._primary_key_name == "user_id"
    assert RgBaseUser.name.owner_class is RgBaseUser
    assert RgChildUser.name.owner_class is RgChildUser
    assert (RgChildUser.name == "x").left.full_name() == "rg_child_users.name"


def test_model_init_validation_and_defaults():
    with pytest.raises(TypeError, match="nmae"):
        RgAuthor(nmae="typo")
    first, second = RgDefaults(), RgDefaults()
    first.tags.append(1)
    assert second.tags == []  # mutable default not shared
    assert first.stamp == datetime(2026, 1, 1)  # callable default evaluated


# ---------------------------------------------------------------------------
# Medium: engine configuration and drivers
# ---------------------------------------------------------------------------

def test_engine_configuration_errors_and_url_parsing():
    set_engine(None)
    with pytest.raises(RuntimeError, match="No database engine configured"):
        get_engine()
    with pytest.raises(ValueError):
        create_engine("mssql://host/db")
    with pytest.raises(ValueError):
        create_engine("postgress://host/db")

    mysql = MySQLEngine("mysql+aiomysql://app:p%40ss%3Aword@db.local:3307/shop")
    assert (mysql.host, mysql.port, mysql.user, mysql.password, mysql.db) == (
        "db.local", 3307, "app", "p@ss:word", "shop"
    )
    assert PostgresEngine("postgresql+asyncpg://u:p@h/db").dsn == "postgresql://u:p@h/db"

    assert SQLiteEngine("sqlite://").db_path == ":memory:"
    assert SQLiteEngine("sqlite:///:memory:").db_path == ":memory:"
    assert SQLiteEngine("sqlite:///rel.db").db_path == "rel.db"
    assert SQLiteEngine("sqlite:////abs/x.db").db_path == "/abs/x.db"
    assert SQLiteEngine("sqlite+aiosqlite:///x.db").db_path == "x.db"


@pytest.mark.asyncio
async def test_postgres_insert_returns_custom_primary_key():
    eng = PostgresEngine("postgresql://u:p@localhost/db")
    captured = {}

    class FakeConn:
        async def fetchrow(self, sql, *params):
            captured["sql"] = sql
            return {"user_id": 7}

    class FakePool:
        def acquire(self):
            @asynccontextmanager
            async def acquire():
                yield FakeConn()
            return acquire()

    eng._pool = FakePool()
    assert await eng.execute_insert("INSERT INTO u (name) VALUES (?)", ("a",), pk_name="user_id") == 7
    assert captured["sql"] == "INSERT INTO u (name) VALUES ($1) RETURNING user_id"


def test_mysql_paramstyle_conversion():
    sql = "SELECT * FROM t WHERE a = ? AND b LIKE '50%' AND c = %s"
    assert _to_mysql_paramstyle(sql) == "SELECT * FROM t WHERE a = %s AND b LIKE '50%%' AND c = %s"


@pytest.mark.asyncio
async def test_sqlite_engine_falls_back_without_aiosqlite_internals(engine):
    """SQLiteEngine runs each statement in one aiosqlite thread round trip via
    aiosqlite's internal Connection._execute; without it, the public cursor API
    must give the same results."""
    from lunarphase.db.engine import _sqlite_dicts, _sqlite_lastrowid, _sqlite_rowcount, _sqlite_rows

    class PublicOnly:  # exposes only aiosqlite's public execute()
        def __init__(self, conn):
            self._real = conn

        def execute(self, sql, params=()):
            return self._real.execute(sql, params)

    conn = PublicOnly(engine._conn)
    new_id = await SQLiteEngine._call(conn, _sqlite_lastrowid, "INSERT INTO rg_tags (code, label) VALUES (?, ?)", ("x", "X"))
    assert isinstance(new_id, int)
    assert await SQLiteEngine._call(conn, _sqlite_rowcount, "UPDATE rg_tags SET label = ? WHERE code = ?", ("Y", "x")) == 1
    columns, rows = await SQLiteEngine._call(conn, _sqlite_rows, "SELECT code, label FROM rg_tags", ())
    assert columns == ("code", "label") and [tuple(r) for r in rows] == [("x", "Y")]
    assert await SQLiteEngine._call(conn, _sqlite_dicts, "SELECT code FROM rg_tags", ()) == [{"code": "x"}]


def test_field_names_cannot_hide_model_methods():
    with pytest.raises(TypeError, match="clashes with Model.first"):
        class Person(Model):
            __tablename__ = "rg_people"
            first = StringField()  # would hide Model.first()
    with pytest.raises(TypeError, match="reserved"):
        class Snap(Model):
            __tablename__ = "rg_snaps"
            _snapshot = StringField()


@pytest.mark.asyncio
async def test_exists_does_not_count(engine, authors):
    issued = []
    original = engine.fetch_one

    async def spy(sql, params=()):
        issued.append(sql)
        return await original(sql, params)

    engine.fetch_one = spy
    assert await RgAuthor.where(name="Author 1").exists() is True
    assert await RgAuthor.where(name="nobody").exists() is False
    assert await RgPost.query().group_by("author_id").exists() is True
    assert all("COUNT" not in sql and sql.endswith("LIMIT 1") for sql in issued)


def test_placeholders_inside_literals_and_comments_are_kept():
    from lunarphase.db.engine import _to_mysql_paramstyle, _to_postgres_paramstyle

    sql = "SELECT * FROM t WHERE note = 'why?' AND \"odd?col\" = ? -- really?\nAND x = ? /* ok? */"
    assert _to_postgres_paramstyle(sql) == (
        "SELECT * FROM t WHERE note = 'why?' AND \"odd?col\" = $1 -- really?\nAND x = $2 /* ok? */"
    )
    assert _to_postgres_paramstyle("SELECT 'it''s?', ?") == "SELECT 'it''s?', $1"
    assert _to_mysql_paramstyle("SELECT * FROM t WHERE note = 'why? 50%' AND a LIKE ? AND b = %s") == (
        "SELECT * FROM t WHERE note = 'why? 50%%' AND a LIKE %s AND b = %s"
    )


@pytest.mark.asyncio
async def test_changes_after_a_commit_are_saved_by_the_next_commit(engine, authors):
    # Used to be lost silently: commit() stopped tracking loaded instances
    # while they stayed in the identity map.
    uow = UnitOfWork()
    async with uow.begin():
        author = await RgAuthor.where(name="Author 0").first()
        author.name = "first"
        await uow.commit()
        author.name = "second"  # saved when the block ends

        created = RgAuthor(name="new")
        uow.register_new(created)
        await uow.commit()
        created.name = "renamed"  # an inserted instance is tracked too

        gone = await RgAuthor.where(name="Author 1").first()
        uow.register_deleted(gone)
        await uow.commit()
        gone.name = "ghost"  # deleted: no longer tracked, nothing re-inserted
    names = sorted(a.name for a in await RgAuthor.all())
    assert names == ["Author 2", "renamed", "second"]

    async with uow.begin():
        author = await RgAuthor.where(name="second").first()
        author.name = "third"
        await uow.commit()
        author.name = "discarded"
        await uow.rollback()  # reverts to the last committed value
        assert author.name == "third" and not author.is_dirty
    assert await RgAuthor.where(name="third").exists()
