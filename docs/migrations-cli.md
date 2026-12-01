# Migrations & CLI Reference Tutorial

This document covers automated database schema diffing (`SchemaDiffEngine`), migration file generation, and CLI terminal commands.

---

## 1. Command Line Tool (`lunarphase`)

The `lunarphase` CLI manages database schema migrations, status inspections, and rollbacks.

### CLI Commands Summary

| Command Syntax | Description | Example Usage |
|---|---|---|
| `lunarphase status` | Displays current migration status and pending files | `lunarphase status` |
| `lunarphase make:migration <name>` | Generates a new DDL schema migration file | `lunarphase make:migration "create_users_table"` |
| `lunarphase migrate` | Applies all pending migrations as one batch (`--step`: one batch each) | `lunarphase migrate` |
| `lunarphase rollback` | Rolls back the last batch (`--step N`: the last N migrations, `--batch N`: batch N) | `lunarphase rollback --step 2` |
| `lunarphase reset` | Rolls back every migration | `lunarphase reset` |
| `lunarphase refresh` | `reset` (or `rollback --step N`), then `migrate` | `lunarphase refresh --step 1` |
| `lunarphase fresh` | Drops **every table** in the database, then `migrate` | `lunarphase fresh --force` |

The Laravel names are accepted as aliases: `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh` and `migrate:status`.

### Configuration

Every command needs to know which database to use; `make:migration` also needs to know where your models live. Use flags or environment variables:

| Flag | Environment variable | Purpose |
|---|---|---|
| `--database-url`, `-d` | `LUNARPHASE_DATABASE_URL` | Database URL, e.g. `sqlite:///app.db`, `postgresql://user:pass@host/db`, `mysql://user:pass@host/db` |
| `--models`, `-m` (repeatable) | `LUNARPHASE_MODELS` (comma-separated) | Importable module(s) that define your models, e.g. `myapp.models` |
| `--migrations-dir` | `LUNARPHASE_MIGRATIONS_DIR` | Where migration files live (default: `migrations`) |

```bash
lunarphase make:migration "create_users_table" --models myapp.models --database-url sqlite:///app.db
lunarphase migrate --database-url sqlite:///app.db
```

Modules are imported from the current directory. Base classes that should not get a table are marked abstract:

```python
class TimestampedModel(Model):
    __abstract__ = True
    created_at = DateTimeField()
```

The CLI exits with status `0` on success, `1` when a command fails and `2` for configuration errors.

---

## 2. Step-by-Step CLI Migration Walkthrough

### Step 2.1: Checking Migration Status

Check current database migration state:

```bash
$ lunarphase status

--- LunarPhaseORM Migration Status ---
No migrations found.
--------------------------------------
```

### Step 2.2: Generating Migration Files

Generate a new migration script based on your defined models:

```bash
$ lunarphase make:migration "create_users_table" --models myapp.models
Created migration file: migrations/1723872000_create_users_table.py
```

The diff compares each model with the live table:

- a missing table becomes `CREATE TABLE` (columns in declaration order, with `NOT NULL` and literal `DEFAULT`s);
- a model field missing from the table becomes `ADD COLUMN` (a `NOT NULL` column without a default is added as nullable, because existing rows would violate it);
- a table column no longer declared on the model becomes `DROP COLUMN`. **Review generated files before running them**: dropping a column deletes its data. On SQLite, `DROP COLUMN` (also used by the downgrade of `ADD COLUMN`) requires SQLite 3.35 or newer.

Column type changes are not detected yet.

### Step 2.3: Generated Migration File Structure

The CLI creates a Python migration script exporting `upgrade(engine)` and `downgrade(engine)` functions:

```python
"""
Migration generated automatically by LunarPhaseORM
Timestamp: 1723872000
"""

async def upgrade(engine):
    sql_statements = [
        "CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(255) NOT NULL, age INTEGER DEFAULT 18);"
    ]
    for sql in sql_statements:
        await engine.execute(sql)

async def downgrade(engine):
    sql_statements = [
        "DROP TABLE IF EXISTS users;"
    ]
    for sql in sql_statements:
        await engine.execute(sql)
```

### Step 2.4: Applying Migrations (`lunarphase migrate`)

Execute pending migrations. Each migration and its bookkeeping row run in one transaction, so a failing migration leaves no partial changes (except on MySQL, where DDL commits implicitly):

```bash
$ lunarphase migrate
Applying migration: 1723872000_create_users_table.py
Successfully applied: 1723872000_create_users_table.py (batch 1)
```

### Step 2.5: Verifying Updated Status

```bash
$ lunarphase status

--- LunarPhaseORM Migration Status ---
 [X] 1723872000_create_users_table.py (batch 1, applied: 2026-08-17 10:15:00)
--------------------------------------
```

### Step 2.6: Rolling Back Migrations (`lunarphase rollback`)

Revert the last batch, newest migration first:

```bash
$ lunarphase rollback
Rolling back migration: 1723872000_create_users_table.py
Successfully rolled back: 1723872000_create_users_table.py
```

### Batches, `reset`, `refresh` and `fresh` (like Laravel)

Every `lunarphase migrate` run records the migrations it applies as one **batch**, numbered from 1. `status` shows each migration's batch.

| Laravel | LunarPhaseORM | Effect |
|---|---|---|
| `migrate --step` | `migrate --step` | each pending migration becomes its own batch |
| `migrate:rollback` | `rollback` | reverts the last batch, newest migration first |
| `migrate:rollback --step=2` | `rollback --step 2` | reverts the last 2 migrations, whatever their batch |
| `migrate:rollback --batch=3` | `rollback --batch 3` | reverts batch 3 |
| `migrate:reset` | `reset` | reverts every migration |
| `migrate:refresh` | `refresh` | `reset`, then `migrate` |
| `migrate:refresh --step=1` | `refresh --step 1` | reverts the last migration, then `migrate` |
| `migrate:fresh` | `fresh` | drops every table, then `migrate` |

- Each migration is reverted in its own transaction, together with its bookkeeping row (MySQL commits DDL implicitly, so there it is best effort). Before anything is reverted, all the files involved are checked: if one is missing, nothing is rolled back.
- `fresh` drops **every table of the database** (the current schema on PostgreSQL), not only the ones created by migrations. Foreign keys are disabled while dropping: `PRAGMA foreign_keys` on SQLite, `FOREIGN_KEY_CHECKS` on MySQL, `CASCADE` on PostgreSQL. Views are not dropped, except that PostgreSQL's `CASCADE` removes views on the dropped tables.
- `fresh` asks you to type `yes`. Without a terminal (CI, scripts), it refuses unless you pass `--force`.
- A bookkeeping table created by an older version gets the `batch` column automatically. Every migration recorded before then counts as its own batch, so `rollback` keeps reverting those one at a time.
- From Python: `MigrationRunner(dir).migrate(step=...)`, `.rollback(step=..., batch=...)`, `.reset()`, `.refresh(step=...)`, `.fresh()` and `.drop_all_tables()`. Each returns the names it applied, reverted or dropped.

---

## 3. Foreign Keys in Migrations

`make:migration` creates a `FOREIGN KEY ... ON DELETE ...` constraint for every [`ForeignKeyField`](models-and-fields.md#foreign-keys-foreignkeyfield):

| Change | SQLite | PostgreSQL / MySQL |
|---|---|---|
| New table | `REFERENCES ...` in the column definition | `ALTER TABLE ... ADD CONSTRAINT fk_<table>_<column> ...` after all tables are created |
| New `ForeignKeyField` column | `ADD COLUMN ... REFERENCES ...` | `ADD COLUMN`, then `ADD CONSTRAINT` |
| `on_delete` or target changed | warning, not generated | `DROP` the old constraint, `ADD` the new one |
| Column no longer a `ForeignKeyField` | warning, not generated | `DROP CONSTRAINT` (`DROP FOREIGN KEY` on MySQL) |
| Column dropped | dropped with its constraint | constraint dropped first, then the column |

- Models may be passed in any order and may reference each other in a cycle. Referenced tables are created first, and the downgrade drops the constraints before the tables.
- Running `make:migration` again after `migrate` finds no changes: existing constraints are read from the database (`PRAGMA foreign_key_list`, `pg_constraint`, `information_schema`).
- **SQLite** cannot add, change or remove the constraint of an existing column without rebuilding the table. The generator then emits a `MigrationWarning` and leaves the change out. To apply such a change, rebuild the table yourself with [SQLite's procedure](https://www.sqlite.org/lang_altertable.html#otheralter), outside `lunarphase migrate`. The rebuild needs foreign keys turned off, which is impossible inside a migration because each one runs in a transaction. With foreign keys on, dropping the old table fires the `ON DELETE` actions of other tables, so for example `CASCADE` would delete their rows.
- Constraint names are `fk_<table>_<column>`, shortened with a hash past 60 characters.

---

## 4. Indexes in Migrations

`make:migration` creates the [indexes](models-and-fields.md#indexes-and-unique-columns) a model declares (`unique=True`, `index=True`, `__indexes__`) and keeps them in sync:

| Model change | Migration |
|---|---|
| new index (also on an existing table) | `CREATE [UNIQUE] INDEX` after the columns and foreign keys |
| index removed | `DROP INDEX` before columns are dropped (SQLite cannot drop an indexed column) |
| `index=True` → `unique=True`, or other columns | drop and create again |

- Existing indexes are read back from the database (`PRAGMA index_list`, `pg_index`, `information_schema.STATISTICS`), so running `make:migration` again finds nothing to do.
- Only indexes named `ix_...` / `uq_...` or named in the model are managed. Others are never dropped.
- The downgrade restores dropped indexes and drops created ones.
- Creating a `UNIQUE` index fails when the table already holds duplicates. Clean them up first.

