# Migrations, seeders and the CLI

**Migrations** keep your database's tables in step with your models, **seeders** fill the database with data, and the **`lunarphase` command** runs both. This guide covers the command, generating and running migrations, what changes are detected on each database, writing migrations by hand, and seeders and factories.

!!! tip "New to LunarPhaseORM?"

    The tutorial introduces migrations in [chapter 2](tutorial/02-models-and-migrations.md), changes them in [chapter 6](tutorial/06-changing-models.md), and adds seeders and factories in [chapter 9](tutorial/09-testing.md).

---

## The `lunarphase` command

### Configuration

Every command needs to know which database to use; `make:migration` also needs to know where your models live. Use flags or environment variables:

| Flag | Environment variable | Purpose |
|---|---|---|
| `--database-url`, `-d` | `LUNARPHASE_DATABASE_URL` | Database URL, e.g. `sqlite:///app.db`, `postgresql://user:pass@host/db`, `mysql://user:pass@host/db` |
| `--models`, `-m` (repeatable) | `LUNARPHASE_MODELS` (comma-separated) | Importable module(s) that define your models, e.g. `myapp.models` |
| `--migrations-dir` | `LUNARPHASE_MIGRATIONS_DIR` | Where migration files live (default: `migrations`) |
| `--seeders-dir` | `LUNARPHASE_SEEDERS_DIR` | Where seeders live (default: `seeders`) |
| `--echo` | | Print every SQL statement |

```bash
lunarphase make:migration create_users_table --models myapp.models --database-url sqlite:///app.db
lunarphase migrate --database-url sqlite:///app.db
```

- Modules are imported from the current directory, so run the command in your project's folder.
- The command exits with status `0` on success, `1` when a command fails and `2` for configuration errors, so scripts can stop on failure.

### Commands

| Command | What it does |
|---|---|
| `lunarphase status` | Lists applied migrations (with their batch and time) and pending ones |
| `lunarphase make:migration <name>` | Compares the models with the database and writes a migration file |
| `lunarphase migrate` | Applies all pending migrations as one batch (`--step`: one batch each) |
| `lunarphase rollback` | Reverts the last batch (`--step N`: the last N migrations, `--batch N`: batch N) |
| `lunarphase reset` | Reverts every migration |
| `lunarphase refresh` | `reset` (or `rollback --step N`), then `migrate` |
| `lunarphase fresh` | Drops **every table** in the database, then `migrate` |
| `lunarphase make:seeder <Name>` | Creates a seeder file in `seeders/` |
| `lunarphase db:seed` | Runs `DatabaseSeeder` (`--class Name`: another seeder) in one transaction |

- `migrate`, `refresh` and `fresh` take `--seed` to run `DatabaseSeeder` afterwards, or `--seeder Name` for another one.
- The Laravel names are accepted as aliases: `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `migrate:status`, and `seed` for `db:seed`.

---

## Generating a migration

```bash
lunarphase make:migration add_comments
```

`make:migration` reads your models and the database's current tables, columns, foreign keys and indexes, and writes the SQL that turns one into the other:

| Model change | Generated SQL |
|---|---|
| A new model | `CREATE TABLE`, its indexes and foreign keys |
| A new field | `ADD COLUMN` (a `NOT NULL` field without a default is added as nullable first, [see below](#adding-a-not-null-column-to-a-table-with-rows)) |
| A removed field | `DROP COLUMN`, which deletes its data (SQLite needs 3.35 or newer) |
| A changed type, `nullable` or `default` | `ALTER COLUMN` / `MODIFY COLUMN`, or a table rebuild on SQLite ([Changed columns](#changed-columns)) |
| A new, changed or removed foreign key | [Foreign keys in migrations](#foreign-keys-in-migrations) |
| A new, changed or removed index | [Indexes in migrations](#indexes-in-migrations) |
| Nothing | `No schema changes detected.`, and no file |

!!! warning "Always read a generated migration before running it"

    - **Renaming a field** looks like removing one field and adding another: the migration adds the new column and drops the old one, **with its data**. Edit the file to rename instead (`ALTER TABLE books RENAME COLUMN title TO name`), or write the migration by hand.
    - **Removing a model** leaves its table alone: tables of models you no longer pass are never dropped. Drop them in a hand-written migration if you want them gone.

### The migration file

```python
"""
Migration generated automatically by LunarPhaseORM
Timestamp: 1723872000
"""

# SQLite tables this migration rebuilds; `lunarphase migrate` runs it with
# foreign keys off and checks these tables before committing.
SQLITE_REBUILT_TABLES = []

async def upgrade(engine):
    sql_statements = ['CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(255) NOT NULL);']
    for sql in sql_statements:
        await engine.execute(sql)

async def downgrade(engine):
    sql_statements = ['DROP TABLE IF EXISTS users;']
    for sql in sql_statements:
        await engine.execute(sql)
```

- `upgrade(engine)` applies the change and `downgrade(engine)` undoes it.
- The file name starts with the time it was created, so migrations run in the order they were made.
- `SQLITE_REBUILT_TABLES` lists the tables a migration rebuilds on SQLite ([SQLite table rebuilds](#sqlite-table-rebuilds)).

### SQL for one kind of database

The SQL is written for the database `make:migration` read: `INTEGER PRIMARY KEY AUTOINCREMENT` on SQLite, `SERIAL PRIMARY KEY` on PostgreSQL, `INT AUTO_INCREMENT PRIMARY KEY` on MySQL, and so on. Migrations generated on SQLite therefore fail on PostgreSQL or MySQL. Generate them on the kind of database you deploy to ([Going to production](tutorial/10-production.md#migrations-belong-to-one-kind-of-database)).

### Writing a migration by hand

For renames, data changes and anything else the generator does not write, create a file in `migrations/` yourself:

```python title="migrations/1796300000_fill_view_counts.py"
async def upgrade(engine):
    await engine.execute("UPDATE posts SET views = 0 WHERE views IS NULL")


async def downgrade(engine):
    pass   # nothing to undo
```

- Every `.py` file in the folder (except `__init__.py`) is a migration, and they run in file-name order. Start the name with the current Unix time (`date +%s` on macOS and Linux) so it runs after the existing ones.
- `engine` is the database engine: use `execute()`, `execute_many()` and `fetch_all()` ([Run SQL yourself](getting-started.md#run-sql-yourself)). Models work too.
- Write `downgrade()` so `rollback` can undo the migration, or leave it empty when there is nothing to undo.

---

## Running migrations

```bash
lunarphase migrate
lunarphase status
```

- `migrate` applies the files that have not run yet, oldest first, and records each in the `_lunarphase_migrations` table, so running it again does nothing until there is a new file.
- Each migration runs in its own transaction, together with its record, so a failing migration leaves no partial changes and stops the command (except on MySQL, where `CREATE`, `ALTER` and `DROP` commit implicitly).
- Migrations always run on the primary database, never on a read replica.

### Batches, `rollback`, `reset`, `refresh` and `fresh`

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
- `rollback`, `reset`, `refresh` and `fresh` delete data. Use them in development; on production, fix mistakes with a new migration.
- A bookkeeping table created by an older version gets the `batch` column automatically. Every migration recorded before then counts as its own batch, so `rollback` keeps reverting those one at a time.

### From Python

```python
from lunarphase import MigrationRunner

runner = MigrationRunner("migrations")
await runner.migrate()
```

`MigrationRunner(dir)` has `migrate(step=...)`, `rollback(step=..., batch=...)`, `reset()`, `refresh(step=...)`, `fresh()` and `drop_all_tables()`. Each returns the names it applied, reverted or dropped. Tests use `fresh()` to start every test from empty tables ([chapter 9](tutorial/09-testing.md#testsconftestpy-a-database-for-the-tests)).

---

## Foreign keys in migrations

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

## Indexes in migrations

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

## Changed columns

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

## Seeders and factories

**Factories** build model objects with demo or test data; **seeders** fill a database with them, like Laravel's.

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
