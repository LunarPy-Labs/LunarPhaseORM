"""Connection pool settings and read replicas.

Routing runs on SQLite files (each "replica" is another file, so the rows show
where a query went). Pool settings, driver errors and failover run on MySQL /
PostgreSQL when LUNARPHASE_TEST_*_URL is set.
"""
import asyncio
import logging
import os
from urllib.parse import urlsplit

import pytest
import pytest_asyncio

from lunarphase import Model, StringField, create_engine
from lunarphase.db import engine as engine_module
from lunarphase.migrations.diff import MigrationDiff
from lunarphase.migrations.runner import MigrationRunner

LIVE = [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]


class RpItem(Model):
    __tablename__ = "rp_items"
    name = StringField()


async def make_database(path, name):
    engine = engine_module.SQLiteEngine(f"sqlite:///{path}")
    await engine.execute("CREATE TABLE rp_items (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(255))")
    await engine.execute("INSERT INTO rp_items (name) VALUES (?)", (name,))
    await engine.disconnect()


@pytest_asyncio.fixture
async def files(tmp_path):
    for name in ("primary", "replica1", "replica2"):
        await make_database(tmp_path / f"{name}.db", name)
    return {name: f"sqlite:///{tmp_path / name}.db" for name in ("primary", "replica1", "replica2")}


async def source():
    """Which database answered: each file holds one row with its own name."""
    return (await RpItem.first()).name


async def in_new_task(coro_fn):
    """Run in a fresh task: its context starts without the sticky mark of earlier writes."""
    return await asyncio.create_task(coro_fn())


@pytest.mark.asyncio
async def test_reads_go_to_replicas_in_turn_and_writes_to_the_primary(files):
    engine = create_engine(files["primary"], replicas=[files["replica1"], files["replica2"]])
    assert len(engine.replicas) == 2

    async def reads():
        return [await source() for _ in range(3)] + [(await engine.fetch_one("SELECT name FROM rp_items"))["name"]]

    assert await in_new_task(reads) == ["replica1", "replica2", "replica1", "replica2"]

    async def write_then_read():
        await RpItem.create(name="new")
        return sorted(i.name for i in await RpItem.all())

    assert await in_new_task(write_then_read) == ["new", "primary"]  # sticky: the primary answered
    assert await in_new_task(source) in ("replica1", "replica2")  # other tasks still use replicas


@pytest.mark.asyncio
async def test_transactions_primary_scope_and_locking_reads_use_the_primary(files):
    engine = create_engine(files["primary"], replicas=[files["replica1"]])

    async def scoped():
        async with engine.transaction():
            in_transaction = await source()
        with engine.primary():
            in_with = await source()
        async with engine.primary():
            in_async_with = await source()
        return in_transaction, in_with, in_async_with, await source()

    assert await in_new_task(scoped) == ("primary", "primary", "primary", "replica1")
    assert engine._route("  with x as (select 1) select * from x") is engine.replicas[0]
    assert engine._route("SELECT * FROM t FOR UPDATE") is None
    assert engine._route("select * from t for share") is None
    assert engine._route("SELECT * FROM t LOCK IN SHARE MODE") is None
    assert engine._route("UPDATE t SET a = 1") is None
    assert engine._route("SELECT 1") is None  # a locking read counts as a write for sticky reads


@pytest.mark.asyncio
async def test_sticky_false_keeps_reading_from_replicas(files):
    create_engine(files["primary"], replicas=[files["replica1"]], sticky=False)

    async def write_then_read():
        await RpItem.create(name="new")
        return await source()

    assert await in_new_task(write_then_read) == "replica1"


@pytest.mark.asyncio
async def test_unreachable_replica_is_left_out_for_a_while(files, tmp_path, caplog, monkeypatch):
    missing = f"sqlite:///{tmp_path / 'no-such-dir' / 'replica.db'}"
    engine = create_engine(files["primary"], replicas=[missing, files["replica1"]])
    caplog.set_level(logging.WARNING, logger="lunarphase")

    async def reads():
        return [await source() for _ in range(3)]

    assert await in_new_task(reads) == ["replica1", "replica1", "replica1"]  # tried once, then skipped
    warnings = [r.getMessage() for r in caplog.records if r.name == "lunarphase"]
    assert len(warnings) == 1 and "could not be reached" in warnings[0] and "no-such-dir" in warnings[0]

    engine._replica_down_until = [float("inf")] * 2  # every replica down: the primary answers
    assert await in_new_task(source) == "primary"

    monkeypatch.setattr(engine_module, "REPLICA_RETRY_AFTER", 0.0)
    engine._replica_down_until = [0.0, 0.0]
    caplog.clear()
    assert await in_new_task(source) == "replica1"
    assert len(caplog.records) == 1  # the missing replica was tried again


@pytest.mark.asyncio
async def test_other_errors_on_a_replica_are_raised(files, tmp_path):
    empty = tmp_path / "empty.db"
    empty.touch()
    create_engine(files["primary"], replicas=[f"sqlite:///{empty}"])
    with pytest.raises(Exception, match="no such table"):
        await in_new_task(source)


@pytest.mark.asyncio
async def test_migrations_read_from_the_primary(files, tmp_path):
    engine = create_engine(files["primary"], replicas=[files["replica1"]], sticky=False)
    await engine.execute("DROP TABLE rp_items")

    async def run():
        runner = MigrationRunner(str(tmp_path / "migrations"))
        await runner.make_migration("items", [RpItem])
        await runner.migrate()
        assert len(await runner.applied()) == 1  # the bookkeeping table exists on the primary only
        assert await MigrationDiff.generate_diff([RpItem]) == ([], [])

    # The replica still has rp_items (so a diff read there finds nothing to
    # create) and no migrations table (so reading the bookkeeping there fails).
    await in_new_task(run)


@pytest.mark.asyncio
async def test_replica_statements_are_logged_with_their_replica(files, caplog):
    create_engine(files["primary"], replicas=[files["replica1"]])
    caplog.set_level(logging.DEBUG, logger="lunarphase.sql")
    await in_new_task(source)
    assert [r.getMessage() for r in caplog.records][-1].startswith("[replica 1] SELECT")


@pytest.mark.asyncio
async def test_disconnect_closes_the_replicas(files):
    engine = create_engine(files["primary"], replicas=[files["replica1"]])
    await in_new_task(source)
    replica = engine.replicas[0]
    assert replica._conn is not None
    await engine.disconnect()
    assert replica._conn is None


def test_option_validation():
    with pytest.raises(ValueError, match="pool_size must be an integer of at least 1"):
        create_engine("sqlite:///:memory:", pool_size=0)
    with pytest.raises(ValueError, match="pool_min_size .5. cannot exceed pool_size .2."):
        create_engine("sqlite:///:memory:", pool_size=2, pool_min_size=5)
    with pytest.raises(ValueError, match="pool_recycle must be a positive number"):
        create_engine("sqlite:///:memory:", pool_recycle=-1)
    with pytest.raises(ValueError, match="connect_timeout must be a positive number"):
        create_engine("sqlite:///:memory:", connect_timeout=True)
    with pytest.raises(TypeError, match="connect_args must be a dict"):
        create_engine("sqlite:///:memory:", connect_args=["x"])
    with pytest.raises(TypeError, match="list of URLs"):
        create_engine("sqlite:///:memory:", replicas="sqlite:///b.db")
    with pytest.raises(ValueError, match=r"replica mysql://db:3306/app is not a sqlite database"):
        create_engine("sqlite:///:memory:", replicas=["mysql://user:secret@db:3306/app"])
    engine = create_engine("sqlite:///:memory:", pool_size=5, pool_recycle=30)
    assert engine.pool_options.size == 5 and engine.pool_options.recycle == 30.0  # ignored by SQLite


@pytest.mark.asyncio
async def test_sqlite_connect_args():
    engine = create_engine("sqlite:///:memory:", connect_args={"timeout": 1.5})
    assert await engine.fetch_one("SELECT 1 AS one") == {"one": 1}
    engine = create_engine("sqlite:///:memory:", connect_args={"isolation_level": "DEFERRED"})
    with pytest.raises(ValueError, match="isolation_level is managed"):
        await engine.connect()


# ---------------------------------------------------------------------------
# MySQL / PostgreSQL
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("url", LIVE)
async def test_pool_settings_reach_the_driver(url):
    engine = create_engine(url, pool_size=3, pool_min_size=1, pool_recycle=60, connect_timeout=5)
    await engine.connect()
    pool = engine._pool
    if engine.dialect == "postgres":
        assert (pool.get_min_size(), pool.get_max_size()) == (1, 3)
        assert pool._max_inactive_connection_lifetime == 60
    else:
        assert (pool.minsize, pool.maxsize, pool._recycle) == (1, 3, 60)
    await engine.disconnect()

    engine = create_engine(url, pool_size=2)  # below asyncpg's default minimum of 10
    assert (await engine.fetch_one("SELECT 1 AS one"))["one"] == 1
    await engine.disconnect()


@pytest.mark.asyncio
@pytest.mark.parametrize("url", LIVE)
async def test_connect_args_reach_the_driver(url):
    if url.startswith("mysql"):
        engine = create_engine(url, connect_args={"charset": "latin1"})
        row = await engine.fetch_one("SELECT @@character_set_client AS cs")
        assert row["cs"] == "latin1"
        with pytest.raises(ValueError, match="autocommit come from the URL"):
            await create_engine(url, connect_args={"autocommit": False}).connect()
    else:
        engine = create_engine(url, connect_args={"server_settings": {"application_name": "lunarphase-test"}})
        row = await engine.fetch_one("SELECT current_setting('application_name') AS app")
        assert row["app"] == "lunarphase-test"
        with pytest.raises(ValueError, match="dsn comes from the URL"):
            await create_engine(url, connect_args={"dsn": url}).connect()
    await engine.disconnect()


@pytest.mark.asyncio
@pytest.mark.parametrize("url", LIVE)
async def test_replica_routing_and_failover_with_real_drivers(url, caplog):
    parts = urlsplit(url)
    unreachable = parts._replace(netloc=f"{parts.username}:{parts.password}@127.0.0.1:1").geturl()  # port 1: closed
    engine = create_engine(url, replicas=[unreachable, url], connect_timeout=2)
    caplog.set_level(logging.DEBUG)

    async def read():
        return (await engine.fetch_one("SELECT 1 AS one"))["one"]

    assert await in_new_task(read) == 1
    warnings = [r for r in caplog.records if r.name == "lunarphase"]
    assert len(warnings) == 1 and "127.0.0.1:1" in warnings[0].getMessage()
    assert f":{parts.password}@" not in warnings[0].getMessage()  # no credentials in logs
    assert [r.getMessage() for r in caplog.records if r.name == "lunarphase.sql"][-1].startswith("[replica 2] SELECT")
    await engine.disconnect()
