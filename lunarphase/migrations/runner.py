import importlib.util
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from lunarphase.db.engine import get_engine
from lunarphase.migrations.diff import MigrationDiff

MIGRATIONS_DIR = "migrations"

TEMPLATE = '''"""
Migration generated automatically by LunarPhaseORM
Timestamp: {timestamp}
"""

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
    def __init__(self, migrations_dir: str = MIGRATIONS_DIR):
        self.migrations_dir = migrations_dir

    async def init_migration_table(self):
        engine = get_engine()
        dialect = engine.dialect
        if dialect == "mysql":
            sql = """
            CREATE TABLE IF NOT EXISTS _lunarphase_migrations (
                id INT AUTO_INCREMENT PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                applied_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            """
        elif dialect in ("postgres", "postgresql"):
            sql = """
            CREATE TABLE IF NOT EXISTS _lunarphase_migrations (
                id SERIAL PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """
        else:
            sql = """
            CREATE TABLE IF NOT EXISTS _lunarphase_migrations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name VARCHAR(255) NOT NULL,
                applied_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            """
        await engine.execute(sql)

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
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    async def make_migration(self, name: str, models: list) -> Optional[str]:
        safe_name = _safe_migration_name(name)
        upgrade_sql, downgrade_sql = await MigrationDiff.generate_diff(models)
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
        )

        with open(filepath, "w") as f:
            f.write(content)

        print(f"Created migration file: {filepath}")
        return filepath

    async def status(self) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Return (applied rows, pending file names)."""
        await self.init_migration_table()
        engine = get_engine()
        applied = await engine.fetch_all(
            "SELECT name, applied_at FROM _lunarphase_migrations ORDER BY id ASC;"
        )
        applied_names = {r["name"] for r in applied}
        pending = [f for f in self.migration_files() if f not in applied_names]
        return applied, pending

    async def migrate(self):
        await self.init_migration_table()
        engine = get_engine()

        applied_rows = await engine.fetch_all("SELECT name FROM _lunarphase_migrations;")
        applied_names = {r["name"] for r in applied_rows}

        for fname in self.migration_files():
            if fname not in applied_names:
                print(f"Applying migration: {fname}")
                mod = self._load(fname)
                # Schema change and bookkeeping succeed or fail together.
                # (MySQL commits DDL implicitly, so there it is best effort.)
                async with engine.transaction():
                    await mod.upgrade(engine)
                    await engine.execute(
                        "INSERT INTO _lunarphase_migrations (name) VALUES (?);", (fname,)
                    )
                print(f"Successfully applied: {fname}")

    async def rollback(self):
        await self.init_migration_table()
        engine = get_engine()

        applied_rows = await engine.fetch_all(
            "SELECT name FROM _lunarphase_migrations ORDER BY id DESC LIMIT 1;"
        )
        if not applied_rows:
            print("No migrations to rollback.")
            return

        last_fname = applied_rows[0]["name"]
        fpath = os.path.join(self.migrations_dir, last_fname)
        if not os.path.exists(fpath):
            raise FileNotFoundError(
                f"Cannot roll back {last_fname}: file not found in {self.migrations_dir!r}"
            )

        print(f"Rolling back migration: {last_fname}")
        mod = self._load(last_fname)
        async with engine.transaction():
            await mod.downgrade(engine)
            await engine.execute(
                "DELETE FROM _lunarphase_migrations WHERE name = ?;", (last_fname,)
            )
        print(f"Successfully rolled back: {last_fname}")
