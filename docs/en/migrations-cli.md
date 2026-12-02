# Migrations & CLI Reference Tutorial

This document covers automated database schema diffing (`SchemaDiffEngine`), migration file generation, seeders and factories, and CLI terminal commands.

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
| `lunarphase make:seeder <Name>` | Creates a seeder file in `seeders/` | `lunarphase make:seeder UserSeeder` |
| `lunarphase db:seed` | Runs `DatabaseSeeder` (`--class Name`: another seeder) in one transaction | `lunarphase db:seed --class UserSeeder` |

`migrate`, `refresh` and `fresh` take `--seed` to run `DatabaseSeeder` afterwards, or `--seeder Name` for another one.

The Laravel names are accepted as aliases: `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `migrate:status`, and `seed` for `db:seed`.

### Configuration

Every command needs to know which database to use; `make:migration` also needs to know where your models live. Use flags or environment variables:

| Flag | Environment variable | Purpose |
|---|---|---|
| `--database-url`, `-d` | `LUNARPHASE_DATABASE_URL` | Database URL, e.g. `sqlite:///app.db`, `postgresql://user:pass@host/db`, `mysql://user:pass@host/db` |
| `--models`, `-m` (repeatable) | `LUNARPHASE_MODELS` (comma-separated) | Importable module(s) that define your models, e.g. `myapp.models` |
| `--migrations-dir` | `LUNARPHASE_MIGRATIONS_DIR` | Where migration files live (default: `migrations`) |
| `--seeders-dir` | `LUNARPHASE_SEEDERS_DIR` | Where seeders live (default: `seeders`) |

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
| `on_delete` or target changed | the table is [rebuilt](#sqlite-table-rebuilds) | `DROP` the old constraint, `ADD` the new one |
| Column no longer a `ForeignKeyField` | the table is rebuilt | `DROP CONSTRAINT` (`DROP FOREIGN KEY` on MySQL) |
| Column dropped | dropped with its constraint | constraint dropped first, then the column |

- Models may be passed in any order and may reference each other in a cycle. Referenced tables are created first, and the downgrade drops the constraints before the tables.
- Running `make:migration` again after `migrate` finds no changes: existing constraints are read from the database (`PRAGMA foreign_key_list`, `pg_constraint`, `information_schema`).
- **SQLite** has no `ALTER` for constraints, so changing or removing the constraint of an existing column [rebuilds the table](#sqlite-table-rebuilds).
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

---

## 5. Changed Columns

`make:migration` compares every column with the model: its type, whether it is nullable, and its default. Changed columns are altered:

| Database | Statement |
|---|---|
| PostgreSQL | `ALTER TABLE t ALTER COLUMN c TYPE ... USING c::...`, `SET` / `DROP NOT NULL`, `SET` / `DROP DEFAULT` |
| MySQL | `ALTER TABLE t MODIFY COLUMN c <full definition>` |
| SQLite | the table is [rebuilt](#sqlite-table-rebuilds) |

```python
class Item(Model):
    name = StringField(nullable=False)   # was StringField()            -> SET NOT NULL
    qty = IntegerField(default=5)        # was IntegerField(default=0)  -> SET DEFAULT 5
    price = IntegerField()               # was FloatField()             -> TYPE INTEGER
```

- Types are compared per database in a normalized form (`int(11)` = `INTEGER`, `character varying(255)` = `VARCHAR(255)`, and on SQLite only the [type affinity](https://www.sqlite.org/datatype3.html#type_affinity)), so columns created by migrations, or by hand with equivalent types, are never reported as changed.
- Defaults that are SQL expressions, such as `CURRENT_TIMESTAMP` or `nextval(...)`, are left alone. Callable and JSON defaults are applied by Python on insert, so they have no database default.
- Primary keys are not changed.
- The downgrade restores the previous type, nullability and default.
- A type change converts the stored values, which fails when they do not fit (text that is not a number, for example).

### Adding a NOT NULL column to a table with rows

A `NOT NULL` column without a default cannot be added to a table that already has rows, so it is added as nullable first. The next `make:migration` then makes it `NOT NULL`:

1. `make:migration` + `migrate`: the column exists, the old rows hold `NULL`.
2. Fill in the values (a data migration or an `UPDATE`).
3. `make:migration` + `migrate`: `SET NOT NULL`. While `NULL`s remain, this migration fails without changing anything.

Giving the field a `default=` avoids the second step.

### SQLite table rebuilds

SQLite can only add or drop columns, so other changes (a changed type, nullability or default, a changed foreign key) rebuild the table, following [SQLite's procedure](https://www.sqlite.org/lang_altertable.html#otheralter):

1. create the new table with the model's columns;
2. copy the rows;
3. drop the old table and rename the new one;
4. create the indexes again, the model's and any created by hand.

- With foreign keys on, dropping the old table would fire the `ON DELETE` actions of the tables that reference it, so `CASCADE` would delete their rows. A migration that rebuilds tables lists them in `SQLITE_REBUILT_TABLES`. `lunarphase migrate` and `rollback` then turn foreign keys off before the transaction (SQLite ignores the setting inside one) and turn them back on afterwards.
- Before committing, `PRAGMA foreign_key_check` checks the rebuilt tables. Rows pointing at missing parents (for example after adding a foreign key) make the migration fail, and nothing is changed.
- The downgrade rebuilds the table again from its original `CREATE TABLE` statement.
- Tables used by triggers or views are not rebuilt. A `MigrationWarning` says what was left out.
- `MigrationDiff.generate_diff()` wraps such statements in `PRAGMA foreign_keys = OFF / ON`. That only works when they run one by one outside a transaction, so prefer `lunarphase migrate`.

---

## 6. Seeders and Factories

**Factories** build model instances with demo or test data; **seeders** fill a database with them, like Laravel's.

### Factories

Subclass `Factory` for a model and return field values from `definition()`. `n` counts 1, 2, 3, ... per model, which keeps unique values unique:

```python
from lunarphase import Factory

class AuthorFactory(Factory[Author]):
    model = Author

    def definition(self, n: int) -> dict:
        return {"name": f"Author {n}", "email": f"author{n}@example.com"}

class PostFactory(Factory[Post]):
    model = Post

    def definition(self, n: int) -> dict:
        return {"title": f"Post {n}", "author_id": AuthorFactory}  # creates an author

author = await AuthorFactory.create()                 # saved
author = await AuthorFactory.create(name="Ada")       # arguments override the definition
posts = await PostFactory.create_many(10)             # 10 posts with 10 new authors, one transaction
posts = await PostFactory.create_many(3, author_id=author.id)  # all by Ada
draft = AuthorFactory.make()                          # not saved; make_many(n) for several
```

- A definition value that is another factory (class or instance) makes `create()` create that row first and store its primary key. `make()` saves nothing, so such fields must be passed to it.
- `create()` uses `Model.create()`, so model hooks run. `create_many()` inserts in one transaction.
- A variant ("state") is a subclass: `class AdminFactory(AuthorFactory)` whose `definition()` returns `{**super().definition(n), "role": "admin"}`. Factories of one model share its sequence numbers.
- `AuthorFactory.reset_sequence()` starts the numbers at 1 again, for example between tests.
- For realistic data, use a library such as [Faker](https://faker.readthedocs.io/) inside `definition()` (`pip install faker`).

### Seeders

```bash
lunarphase make:seeder DatabaseSeeder   # seeders/database_seeder.py: the seeder db:seed runs
lunarphase make:seeder UserSeeder       # seeders/user_seeder.py
```

```python
# seeders/user_seeder.py
from lunarphase import Seeder
from myapp.factories import AuthorFactory, PostFactory

class UserSeeder(Seeder):
    async def run(self) -> None:
        ada = await AuthorFactory.create(name="Ada")
        await PostFactory.create_many(5, author_id=ada.id)

# seeders/database_seeder.py
from lunarphase import Seeder

class DatabaseSeeder(Seeder):
    async def run(self) -> None:
        await self.call("UserSeeder", "TagSeeder")  # in this order; classes work too
```

```bash
lunarphase db:seed                       # runs DatabaseSeeder
lunarphase db:seed --class UserSeeder    # runs one seeder
lunarphase fresh --force --seed          # drop every table, migrate, seed
```

- `db:seed` imports every file in the seeders directory and finds seeders by class name. The directory's parent and the current directory are put on `sys.path`, so seeders import your models as usual.
- **Seeding is one transaction:** if a seeder raises, everything the run wrote is rolled back and the command exits with status `1`.
- Every seeder prints `Seeding: Name` and `Seeded: Name (12 ms)`.
- In code (for example in tests), run a seeder with `await UserSeeder().run()`.
