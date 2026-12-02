import importlib.util
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence, Tuple

from lunarphase.db.engine import get_engine, on_primary
from lunarphase.migrations.diff import MigrationDiff
from lunarphase.migrations.schema import SchemaExtractor

MIGRATIONS_DIR = "migrations"
MIGRATIONS_TABLE = "_lunarphase_migrations"
_DOUBLE_QUOTE, _BACKTICK = '"', "`"  # identifier quotes

TEMPLATE = '''"""
Migration generated automatically by LunarPhaseORM
Timestamp: {timestamp}
"""

# SQLite tables this migration rebuilds; `lunarphase migrate` runs it with
# foreign keys off and checks these tables before committing.
SQLITE_REBUILT_TABLES = {rebuilt_tables!r}

async def upgrade(engine):
    sql_statements = {upgrade_sql!r}
    for sql in sql_statements:
        await engine.execute(sql)

async def downgrade(engine):
    sql_statements = {downgrade_sql!r}
    for sql in sql_statements:
        await engine.execute(sql)
'''


def _safe_migration_name(name: str) -> str:
    """Keep migration names usable as file names (no path separators)."""
    safe = re.sub(r"[^A-Za-z0-9_]+", "_", name.strip()).strip("_")
    if not safe:
        raise ValueError(f"Invalid migration name: {name!r}")
    return safe


class MigrationRunner:
    """Applies and reverts migration files, Laravel style.

    Every ``migrate`` run records its migrations as one *batch*; ``rollback``
    reverts the last batch (or ``step`` migrations, or a given batch),
    ``reset`` reverts everything, ``refresh`` = reset (or rollback) +
    migrate, and ``fresh`` drops every table and migrates from scratch.
    Each migration runs in its own transaction with its bookkeeping row
    (MySQL commits DDL implicitly, so there it is best effort).
    """

    def __init__(self, migrations_dir: str = MIGRATIONS_DIR):
        self.migrations_dir = migrations_dir

    @on_primary
    async def init_migration_table(self):
        engine = get_engine()
        dialect = engine.dialect
        if dialect == "mysql":
            sql = f"""
            CREATE TABLE IF NOT EXISTS {MIGRATIONS_TABLE} (
                id INT AUTO_INCREMENT PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                batch INT,
                applied_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            """
        elif dialect in ("postgres", "postgresql"):
            sql = f"""
            CREATE TABLE IF NOT EXISTS {MIGRATIONS_TABLE} (
                id SERIAL PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                batch INTEGER,
                applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """
        else:
            sql = f"""
            CREATE TABLE IF NOT EXISTS {MIGRATIONS_TABLE} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name VARCHAR(255) NOT NULL,
                batch INTEGER,
                applied_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            """
        await engine.execute(sql)
        columns = (await SchemaExtractor.extract_from_db(MIGRATIONS_TABLE))["columns"]
        if "batch" not in columns:
            # Created by an older version: every migration applied so far
            # becomes its own batch, so rollback keeps undoing one at a time.
            async with engine.transaction():
                await engine.execute(f"ALTER TABLE {MIGRATIONS_TABLE} ADD COLUMN batch INTEGER;")
                await engine.execute(f"UPDATE {MIGRATIONS_TABLE} SET batch = id WHERE batch IS NULL;")

    @on_primary
    async def applied(self) -> List[Dict[str, Any]]:
        """Applied migrations in the order they ran: ``id``, ``name``, ``batch``, ``applied_at``."""
        await self.init_migration_table()
        return await get_engine().fetch_all(
            f"SELECT id, name, batch, applied_at FROM {MIGRATIONS_TABLE} ORDER BY id ASC;"
        )

    def migration_files(self) -> List[str]:
        if not os.path.isdir(self.migrations_dir):
            return []
        return sorted(
            f for f in os.listdir(self.migrations_dir)
            if f.endswith(".py") and not f.startswith("__")
        )

    def _load(self, fname: str) -> Any:
        fpath = os.path.join(self.migrations_dir, fname)
        spec = importlib.util.spec_from_file_location(fname[:-3], fpath)
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load migration {fpath}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    @on_primary
    async def make_migration(self, name: str, models: list) -> Optional[str]:
        safe_name = _safe_migration_name(name)
        plan = await MigrationDiff.generate_plan(models)
        upgrade_sql, downgrade_sql = plan.upgrade, plan.downgrade
        if not upgrade_sql:
            print("No schema changes detected.")
            return None

        os.makedirs(self.migrations_dir, exist_ok=True)
        timestamp = int(time.time())
        filename = f"{timestamp}_{safe_name}.py"
        filepath = os.path.join(self.migrations_dir, filename)

        content = TEMPLATE.format(
            timestamp=timestamp,
            upgrade_sql=upgrade_sql,
            downgrade_sql=downgrade_sql,
            rebuilt_tables=list(plan.sqlite_rebuilt_tables),
        )

        with open(filepath, "w") as f:
            f.write(content)

        print(f"Created migration file: {filepath}")
        return filepath

    @on_primary
    async def status(self) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Return (applied rows incl. ``batch``, pending file names)."""
        applied = await self.applied()
        applied_names = {r["name"] for r in applied}
        pending = [f for f in self.migration_files() if f not in applied_names]
        return applied, pending

    # ------------------------------------------------------------------
    # migrate
    # ------------------------------------------------------------------
    @on_primary
    async def migrate(self, step: bool = False) -> List[str]:
        """Apply pending migrations as one new batch (``step=True``: one batch
        each, so they can be rolled back one by one). Returns their names."""
        applied, pending = await self.status()
        if not pending:
            print("Nothing to migrate.")
            return []
        engine = get_engine()
        batch = max((r["batch"] or 0 for r in applied), default=0) + 1
        for fname in pending:
            print(f"Applying migration: {fname}")
            mod = self._load(fname)
            rebuilt = getattr(mod, "SQLITE_REBUILT_TABLES", ())
            # Schema change and bookkeeping succeed or fail together.
            # (MySQL commits DDL implicitly, so there it is best effort.)
            async with _sqlite_foreign_keys_off(engine, rebuilt):
                async with engine.transaction():
                    await mod.upgrade(engine)
                    await _check_foreign_keys(engine, rebuilt)
                    await engine.execute(
                        f"INSERT INTO {MIGRATIONS_TABLE} (name, batch) VALUES (?, ?);", (fname, batch)
                    )
            print(f"Successfully applied: {fname} (batch {batch})")
            if step:
                batch += 1
        return pending

    # ------------------------------------------------------------------
    # rollback / reset / refresh / fresh
    # ------------------------------------------------------------------
    @on_primary
    async def rollback(self, step: Optional[int] = None, batch: Optional[int] = None) -> List[str]:
        """Revert the last batch; or the last ``step`` migrations; or batch
        number ``batch``. Returns the reverted names, newest first."""
        if step is not None and batch is not None:
            raise ValueError("pass either step or batch, not both")
        if step is not None and (isinstance(step, bool) or not isinstance(step, int) or step < 1):
            raise ValueError(f"step must be a positive integer, got {step!r}")
        newest_first = list(reversed(await self.applied()))
        if step is not None:
            targets = newest_first[:step]
        else:
            wanted = batch if batch is not None else (newest_first[0]["batch"] if newest_first else None)
            targets = [r for r in newest_first if r["batch"] == wanted]
        return await self._revert(targets)

    @on_primary
    async def reset(self) -> List[str]:
        """Revert every applied migration, newest first."""
        return await self._revert(list(reversed(await self.applied())))

    @on_primary
    async def refresh(self, step: Optional[int] = None) -> Tuple[List[str], List[str]]:
        """``reset()`` (or ``rollback(step=step)``) followed by ``migrate()``."""
        reverted = await (self.rollback(step=step) if step is not None else self.reset())
        return reverted, await self.migrate()

    @on_primary
    async def fresh(self) -> Tuple[List[str], List[str]]:
        """Drop every table in the database (not only migrated ones), then
        apply all migrations as batch 1. Returns (dropped tables, applied)."""
        dropped = await self.drop_all_tables()
        return dropped, await self.migrate()

    async def _revert(self, rows: List[Dict[str, Any]]) -> List[str]:
        if not rows:
            print("Nothing to rollback.")
            return []
        # Check every file first: stopping halfway through a batch would
        # leave it partly reverted.
        missing = [r["name"] for r in rows if not os.path.exists(os.path.join(self.migrations_dir, r["name"]))]
        if missing:
            raise FileNotFoundError(
                f"Cannot roll back {', '.join(missing)}: file not found in {self.migrations_dir!r}; "
                "nothing was rolled back"
            )
        engine = get_engine()
        for row in rows:
            fname = row["name"]
            print(f"Rolling back migration: {fname}")
            mod = self._load(fname)
            rebuilt = getattr(mod, "SQLITE_REBUILT_TABLES", ())
            async with _sqlite_foreign_keys_off(engine, rebuilt):
                async with engine.transaction():
                    await mod.downgrade(engine)
                    await _check_foreign_keys(engine, rebuilt)
                    await engine.execute(f"DELETE FROM {MIGRATIONS_TABLE} WHERE id = ?;", (row["id"],))
            print(f"Successfully rolled back: {fname}")
        return [r["name"] for r in rows]

    @on_primary
    async def drop_all_tables(self) -> List[str]:
        """Drop every table of the current database / schema, with foreign
        keys ignored. Returns the dropped table names."""
        engine = get_engine()
        dialect = engine.dialect
        if dialect == "sqlite":
            rows = await engine.fetch_all(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
            )
            tables = [r["name"] for r in rows]
            # Outside a transaction, so the pragma takes effect.
            await engine.execute("PRAGMA foreign_keys = OFF;")
            try:
                for table in tables:
                    await engine.execute(f"DROP TABLE IF EXISTS {_quote(table, _DOUBLE_QUOTE)};")
            finally:
                await engine.execute("PRAGMA foreign_keys = ON;")
        elif dialect == "postgres":
            rows = await engine.fetch_all(
                "SELECT tablename FROM pg_tables WHERE schemaname = current_schema() ORDER BY tablename;"
            )
            tables = [r["tablename"] for r in rows]
            if tables:
                await engine.execute(f"DROP TABLE IF EXISTS {', '.join(_quote(t, _DOUBLE_QUOTE) for t in tables)} CASCADE;")
        elif dialect == "mysql":
            rows = await engine.fetch_all(
                "SELECT TABLE_NAME AS name FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = 'BASE TABLE' ORDER BY TABLE_NAME;"
            )
            tables = [r["name"] for r in rows]
            if tables:
                async with engine.transaction():  # one connection, so the session setting applies
                    await engine.execute("SET FOREIGN_KEY_CHECKS = 0;")
                    try:
                        await engine.execute(f"DROP TABLE IF EXISTS {', '.join(_quote(t, _BACKTICK) for t in tables)};")
                    finally:
                        await engine.execute("SET FOREIGN_KEY_CHECKS = 1;")
        else:
            raise ValueError(f"drop_all_tables() does not support dialect {dialect!r}")
        for table in tables:
            print(f"Dropped table: {table}")
        return tables


def _quote(identifier: str, quote: str) -> str:
    return quote + identifier.replace(quote, quote * 2) + quote


@asynccontextmanager
async def _sqlite_foreign_keys_off(engine: Any, rebuilt_tables: Sequence[str]) -> AsyncIterator[None]:
    """Foreign keys off around a migration that rebuilds SQLite tables.

    SQLite ignores ``PRAGMA foreign_keys`` inside a transaction, so this runs
    before BEGIN. With foreign keys on, dropping the old table would fire the
    ON DELETE actions of the tables that reference it.
    """
    if not rebuilt_tables or engine.dialect != "sqlite":
        yield
        return
    await engine.execute("PRAGMA foreign_keys = OFF;")
    try:
        yield
    finally:
        await engine.execute("PRAGMA foreign_keys = ON;")


async def _check_foreign_keys(engine: Any, rebuilt_tables: Sequence[str]) -> None:
    """Fail (and roll back) when a rebuilt table has rows pointing at missing parents."""
    if not rebuilt_tables or engine.dialect != "sqlite":
        return
    for table in rebuilt_tables:
        bad = await engine.fetch_all(f'PRAGMA foreign_key_check("{table}");')
        if bad:
            raise RuntimeError(
                f"{table}: {len(bad)} row(s) reference missing rows in {bad[0]['parent']}; nothing was changed"
            )
