"""Laravel-style migration commands: batches, rollback --step/--batch, reset, refresh, fresh.

Runs on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set.
"""
import os

import pytest
import pytest_asyncio

from lunarphase import create_engine
from lunarphase.cli.main import run_cli
from lunarphase.migrations.runner import MIGRATIONS_TABLE, MigrationRunner
from lunarphase.migrations.schema import SchemaExtractor

ENGINES = [pytest.param("sqlite:///:memory:", id="sqlite")] + [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]
TABLES = ["mc_a", "mc_b", "mc_c", "mc_d", "mc_zchild", "mc_parent", "mc_unrelated"]


async def drop_test_tables(engine):
    await engine.execute("DROP VIEW IF EXISTS mc_view")
    for table in ["mc_zchild", *TABLES, MIGRATIONS_TABLE]:
        await engine.execute(f"DROP TABLE IF EXISTS {table}")


@pytest_asyncio.fixture(params=ENGINES)
async def engine(request):
    engine = create_engine(request.param)
    await drop_test_tables(engine)
    yield engine
    await drop_test_tables(engine)


def write_migration(directory, name, table):
    """A migration file that creates ``table`` and drops it again."""
    path = directory / f"{name}.py"
    path.write_text(
        "async def upgrade(engine):\n"
        f"    await engine.execute('CREATE TABLE {table} (id INTEGER PRIMARY KEY)')\n\n"
        "async def downgrade(engine):\n"
        f"    await engine.execute('DROP TABLE {table}')\n"
    )
    return path.name


async def exists(table):
    return bool((await SchemaExtractor.extract_from_db(table))["columns"])


async def batches(runner):
    return [(r["name"], r["batch"]) for r in await runner.applied()]


@pytest.fixture
def runner(tmp_path):
    return MigrationRunner(migrations_dir=str(tmp_path))


@pytest.mark.asyncio
async def test_migrate_records_batches_and_rollback_reverts_the_last_one(engine, runner, tmp_path):
    a, b, c = (write_migration(tmp_path, f"000{i}_{t}", f"mc_{t}") for i, t in enumerate("abc", 1))
    assert await runner.migrate() == [a, b, c]
    d = write_migration(tmp_path, "0004_d", "mc_d")
    assert await runner.migrate() == [d]
    assert await batches(runner) == [(a, 1), (b, 1), (c, 1), (d, 2)]
    assert await runner.migrate() == []  # nothing pending

    assert await runner.rollback() == [d]
    assert not await exists("mc_d") and await exists("mc_c")
    assert await runner.rollback() == [c, b, a]  # the whole batch, newest first
    assert not any([await exists(t) for t in ("mc_a", "mc_b", "mc_c")])
    assert await runner.rollback() == []


@pytest.mark.asyncio
async def test_migrate_step_and_rollback_by_step_or_batch(engine, runner, tmp_path):
    a, b, c = (write_migration(tmp_path, f"000{i}_{t}", f"mc_{t}") for i, t in enumerate("abc", 1))
    await runner.migrate(step=True)
    assert await batches(runner) == [(a, 1), (b, 2), (c, 3)]

    assert await runner.rollback(step=2) == [c, b]
    await runner.migrate()
    assert await batches(runner) == [(a, 1), (b, 2), (c, 2)]  # next batch after the highest left
    assert await runner.rollback(batch=1) == [a]
    assert not await exists("mc_a") and await exists("mc_b")
    assert await runner.rollback(batch=7) == []

    with pytest.raises(ValueError, match="either step or batch"):
        await runner.rollback(step=1, batch=1)
    with pytest.raises(ValueError, match="positive"):
        await runner.rollback(step=0)


@pytest.mark.asyncio
async def test_reset_and_refresh(engine, runner, tmp_path):
    a, b, c = (write_migration(tmp_path, f"000{i}_{t}", f"mc_{t}") for i, t in enumerate("abc", 1))
    await runner.migrate()
    d = write_migration(tmp_path, "0004_d", "mc_d")
    await runner.migrate()

    assert await runner.refresh(step=1) == ([d], [d])
    assert await batches(runner) == [(a, 1), (b, 1), (c, 1), (d, 2)]
    assert await runner.refresh() == ([d, c, b, a], [a, b, c, d])
    assert await batches(runner) == [(a, 1), (b, 1), (c, 1), (d, 1)]

    assert await runner.reset() == [d, c, b, a]
    applied, pending = await runner.status()
    assert applied == [] and pending == [a, b, c, d]
    assert await runner.reset() == []


@pytest.mark.asyncio
async def test_fresh_drops_every_table_then_migrates(engine, runner, tmp_path):
    a = write_migration(tmp_path, "0001_a", "mc_a")
    await runner.migrate()
    # Tables migrations know nothing about, one referencing the other.
    await engine.execute("CREATE TABLE mc_unrelated (id INTEGER PRIMARY KEY)")
    await engine.execute("CREATE TABLE mc_parent (id INTEGER PRIMARY KEY)")
    await engine.execute("CREATE TABLE mc_zchild (id INTEGER PRIMARY KEY, parent_id INTEGER, "
                         "FOREIGN KEY (parent_id) REFERENCES mc_parent (id))")
    await engine.execute("INSERT INTO mc_parent (id) VALUES (1)")
    await engine.execute("INSERT INTO mc_zchild (id, parent_id) VALUES (1, 1)")
    # A view on a table: PostgreSQL refuses to drop the table without CASCADE.
    await engine.execute("CREATE VIEW mc_view AS SELECT id FROM mc_a")

    dropped, applied = await runner.fresh()
    assert {"mc_a", "mc_unrelated", "mc_parent", "mc_zchild", MIGRATIONS_TABLE} <= set(dropped)
    assert applied == [a] and await batches(runner) == [(a, 1)]
    assert await exists("mc_a")
    assert not any([await exists(t) for t in ("mc_unrelated", "mc_parent", "mc_zchild")])
    if engine.dialect == "sqlite":
        assert (await engine.fetch_one("PRAGMA foreign_keys"))["foreign_keys"] == 1  # back on
    # Views are not tables: PostgreSQL drops the ones depending on dropped
    # tables (CASCADE), SQLite and MySQL keep them.
    find_view = {
        "sqlite": "SELECT name FROM sqlite_master WHERE type = 'view' AND name = 'mc_view'",
        "mysql": "SELECT TABLE_NAME FROM information_schema.VIEWS "
                 "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'mc_view'",
        "postgres": "SELECT viewname FROM pg_views WHERE schemaname = current_schema() AND viewname = 'mc_view'",
    }[engine.dialect]
    assert bool(await engine.fetch_all(find_view)) == (engine.dialect != "postgres")


@pytest.mark.asyncio
async def test_bookkeeping_table_from_older_versions_gets_batches(engine, runner, tmp_path):
    a, b = write_migration(tmp_path, "0001_a", "mc_a"), write_migration(tmp_path, "0002_b", "mc_b")
    pk = {"mysql": "INT AUTO_INCREMENT PRIMARY KEY", "postgres": "SERIAL PRIMARY KEY"}.get(
        engine.dialect, "INTEGER PRIMARY KEY AUTOINCREMENT")
    stamp = "TIMESTAMP" if engine.dialect == "postgres" else "DATETIME"
    await engine.execute(f"CREATE TABLE {MIGRATIONS_TABLE} (id {pk}, name VARCHAR(255) NOT NULL, "
                         f"applied_at {stamp} DEFAULT CURRENT_TIMESTAMP)")  # the 0.2.0 layout
    for name, table in ((a, "mc_a"), (b, "mc_b")):  # applied one at a time by an older version
        await engine.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
        await engine.execute(f"INSERT INTO {MIGRATIONS_TABLE} (name) VALUES (?)", (name,))

    assert await batches(runner) == [(a, 1), (b, 2)]  # one batch each, as they were applied
    assert await runner.rollback() == [b]  # still undoes one at a time
    assert await exists("mc_a")


@pytest.mark.asyncio
async def test_missing_file_rolls_back_nothing(engine, runner, tmp_path):
    a, b = write_migration(tmp_path, "0001_a", "mc_a"), write_migration(tmp_path, "0002_b", "mc_b")
    await runner.migrate()
    (tmp_path / a).unlink()
    with pytest.raises(FileNotFoundError, match="nothing was rolled back"):
        await runner.rollback()
    assert await exists("mc_a") and await exists("mc_b")
    assert len(await runner.applied()) == 2


# --- CLI ------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cli_commands_and_aliases(tmp_path, monkeypatch, capsys):
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()
    a, b = write_migration(mig_dir, "0001_a", "mc_a"), write_migration(mig_dir, "0002_b", "mc_b")
    common = ["-d", f"sqlite:///{tmp_path / 'app.db'}", "--migrations-dir", str(mig_dir)]

    assert await run_cli(["migrate", "--step", *common]) == 0
    assert await run_cli(["migrate:status", *common]) == 0
    out = capsys.readouterr().out
    assert f"[X] {a} (batch 1" in out and f"[X] {b} (batch 2" in out

    assert await run_cli(["migrate:rollback", "--step", "1", *common]) == 0
    assert f"Successfully rolled back: {b}" in capsys.readouterr().out
    assert await run_cli(["refresh", *common]) == 0
    assert await run_cli(["reset", *common]) == 0
    assert await run_cli(["status", *common]) == 0
    assert f"[ ] {a} (pending)" in capsys.readouterr().out

    with pytest.raises(SystemExit):  # argparse rejects --step 0
        await run_cli(["rollback", "--step", "0", *common])
    with pytest.raises(SystemExit):  # --step and --batch together
        await run_cli(["rollback", "--step", "1", "--batch", "1", *common])


@pytest.mark.asyncio
async def test_cli_fresh_asks_for_confirmation(tmp_path, monkeypatch, capsys):
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()
    write_migration(mig_dir, "0001_a", "mc_a")
    url = f"sqlite:///{tmp_path / 'app.db'}"
    common = ["-d", url, "--migrations-dir", str(mig_dir)]
    assert await run_cli(["migrate", *common]) == 0

    async def table_count():
        engine = create_engine(url)
        rows = await engine.fetch_all("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'mc_a'")
        await engine.disconnect()
        return len(rows)

    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert await run_cli(["fresh", *common]) == 2  # non-interactive without --force
    assert "--force" in capsys.readouterr().err

    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    assert await run_cli(["migrate:fresh", *common]) == 2
    assert "Cancelled" in capsys.readouterr().out and await table_count() == 1

    prompts = []
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "yes")
    assert await run_cli(["fresh", *common]) == 0
    assert "app.db" in prompts[0] and "EVERY table" in prompts[0]
    assert "Dropped table: mc_a" in capsys.readouterr().out and await table_count() == 1

    assert await run_cli(["fresh", "--force", *common]) == 0  # no prompt
