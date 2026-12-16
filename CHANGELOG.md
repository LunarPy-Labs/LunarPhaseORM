# Changelog

All notable changes to LunarPhaseORM are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). While the version is below 1.0, minor releases (0.x.0) may contain breaking changes.

## [1.0.0] - 2026-12-16

The first stable release. It brings roadmap phases 7 to 9: OR / NOT conditions, aggregates, bulk writes, subqueries, set operations, common table expressions and JSON paths with the same results on SQLite, PostgreSQL and MySQL; web framework integrations (FastAPI, Litestar, Sanic, Starlette) with a Unit of Work per request and Pydantic schemas; foreign keys, indexes and changed-column detection in migrations, with Laravel-style commands; many-to-many relations, nested eager loading and sibling loading against N+1 queries; hooks, soft deletes, savepoints, seeders and factories; connection pool settings and read replicas; type hints and SQL logging. Models are faster and lighter, and the documentation was rewritten as a bilingual (English and Indonesian) tutorial and guide.

From 1.0.0 on, LunarPhaseORM follows semantic versioning: breaking changes only come with a new major version.

### Upgrading from 0.2.0

- `pydantic` is no longer installed with LunarPhaseORM. For `Model.to_pydantic()`, install the extra: `pip install "lunarphase-orm[pydantic]"` (the `fastapi` extra includes it).
- The unused Rust classes `StateTracker`, `QueryCompiler` and `BatchAggregator`, the module `lunarphase.core.state` and the internal `instance._state` attribute are gone. Field values are plain attributes, and row columns that are not model fields are no longer kept on instances.
- A field whose name hides a `Model` attribute, such as `first = StringField()`, raises `TypeError` when the model is defined. Rename the field.
- `where(a and b)` and other uses of Python's `and`, `or` and `not` on conditions raise `TypeError`; one of the conditions used to be dropped silently. Use `&`, `|` and `~`.
- `save()` and `delete()` on a stored object without a primary key value raise `ValueError`.
- `lunarphase rollback` reverts the last **batch** (everything the last `migrate` applied). Pass `--step 1` to revert one migration, as before.
- A nested `engine.transaction()` is a savepoint: when it raises, only its own changes are rolled back. Pass `savepoint=False` to join the outer transaction, as before.
- On MySQL, `engine.execute()` and `query.update()` return the number of rows an `UPDATE` matched, as on SQLite and PostgreSQL.
- On PostgreSQL and MySQL, a JSON `null` behaves like SQL `NULL` in queries, as on SQLite.
- On PostgreSQL, new `JSONField` columns are `JSONB`. Existing `json` columns keep working; convert them only to use set operations on them.
- `count()` on a query with `group_by()` or `distinct()` counts groups or distinct rows.

### Security

- Upgraded `pyo3` from 0.22.6 to 0.30.1, which fixes RUSTSEC-2025-0020 (buffer overflow risk in `PyString::from_object`, affecting pyo3 < 0.24.1).

### Performance

Measured with `benchmarks/orm_benchmark.py`; see [BENCHMARK.md](BENCHMARK.md) for the method and the full table.

| Operation | Before | After |
|---|---|---|
| Reading an attribute | ~0.27 µs | **~0.03 µs** |
| Writing an attribute | 0.29 µs | **0.05 µs** |
| Hydrating a row | 2.09 µs | **0.86 µs** |
| `all()` on 20,000 rows (SQLite) | 80 ms | **41 ms** |
| `save()` (SQLite) | 92 µs | **46 µs** |
| `create()` (SQLite) | 81 µs | **48 µs** |
| `where(id=...).first()` (SQLite) | 135 µs | **56 µs** |
| Memory per instance | 911 bytes | **233 bytes** |

- **Plain attributes.** Field values are stored as plain instance attributes, with a tuple snapshot for dirty tracking, instead of in a per-instance `StateTracker`.
- **Generated hydrators.** Each model gets generated hydrators that read the driver's rows by position, without building a dict per row.
- **One thread round trip per SQLite statement.** Previously each statement took one round trip per cursor step.
- **Cached SQL.** INSERT, UPDATE and DELETE statements are built in Python and cached. PostgreSQL inserts return only the primary key.
- **Faster `exists()`.** It runs `SELECT 1 ... LIMIT 1` instead of `COUNT(*)`.
- **Batched updates.** `UnitOfWork.commit()` writes changed rows in batches: consecutive objects of one model with the same changed columns share one `executemany` (SQLite, PostgreSQL) or `UPDATE ... CASE` statements (MySQL). Changing a field of 1000 loaded rows and committing went from about 33 ms to about 4 ms on SQLite. Objects with save / update hooks or their own `save()` are still saved one by one.
- **Cheaper Unit of Work.** `commit()` with nothing to write opens no transaction (previously a `BEGIN` / `COMMIT` round trip). Loading rows through the identity map adds about half as much time as before, and checking tracked instances for changes is about 1.5× faster.

### Changed

- `Model` no longer uses the Rust `StateTracker`, the Python `PyStateTracker` or the Rust `QueryCompiler`.
  - All three classes are still exported, but the internal `instance._state` attribute is gone.
  - Field values now live in the instance `__dict__`, so `vars(user)` shows them.
  - Row columns that are not model fields are no longer kept on the instance.
- `repr()` shows the model's real primary-key name (e.g. `<Tag code='py'>`).
- Defining a field whose name hides a `Model` attribute (e.g. `first = StringField()`, which would break `Model.first()`) raises `TypeError`. The names `_snapshot`, `_persisted`, `_relation_cache` and `_sibling_group` are reserved.
- Using Python's `and`, `or` or `not` on a query condition (e.g. `where(a and b)`) raises `TypeError`. Previously one of the conditions was silently dropped.
- `save()` and `delete()` on a stored instance that has no primary key value raise `ValueError` instead of running `... WHERE id = NULL`, which matched nothing.
- `count()` on a query with `group_by()` or `distinct()` counts groups / distinct rows.
- On PostgreSQL, migrations create `JSONField` columns as `JSONB` instead of `JSON`. PostgreSQL's `json` type has no equality operator, so `UNION`, `INTERSECT`, `EXCEPT`, `DISTINCT` and `GROUP BY` fail on tables that use it.
  - JSON path queries also work on existing `json` columns.
  - To use set operations on an existing table, convert the column: `ALTER TABLE t ALTER COLUMN c TYPE jsonb USING c::jsonb`.
- `lunarphase rollback` reverts the last **batch**, i.e. everything the last `migrate` applied, like Laravel's `migrate:rollback`. It used to revert one migration file. Pass `--step 1` for the old behaviour. The bookkeeping table gains a `batch` column automatically, and migrations applied by earlier versions count as one batch each, so existing histories still roll back one at a time.
- A nested `engine.transaction()` is a savepoint. When the nested block raises, only its own changes are rolled back, and the outer transaction can go on if the exception is caught. It used to join the outer transaction, so those changes were committed with it. Pass `savepoint=False` for the old behaviour. `bulk_create()` and `UnitOfWork.commit()` called inside a transaction now leave no partial rows behind when they fail.
- MySQL connections set the `FOUND_ROWS` client flag, so `engine.execute()` and `query.update()` return the number of rows an `UPDATE` matched, as on SQLite and PostgreSQL. MySQL previously counted only rows whose values changed.
- Linux wheels target manylinux2014 (glibc 2.17). Since 0.1.3 the x86_64 wheel required glibc 2.34 or newer. Older distributions (Ubuntu 20.04, Debian 11, Amazon Linux 2, RHEL 8) therefore fell back to the source distribution and needed a Rust toolchain to install.

### Added

- **Query builder (roadmap phase 7):**
  - **Conditions:**
    - Combine conditions with `&`, `|` and `~`, or with `and_()`, `or_()` and `not_()`.
    - `or_where()`.
    - New operators `not_in()`, `not_like()` and `between()`.
    - Column-to-column comparisons and arithmetic (`Post.views + 1`). `/` is true division on every database (`7 / 2` is `3.5`), and dividing by zero gives `NULL` instead of an error on PostgreSQL.
  - **Results that do not depend on the database** (see [Database Differences](docs/en/database-differences.md)):
    - `ilike()` / `not_ilike()` and `like(pattern, case_sensitive=True/False)` match with the same case rules everywhere, with `\` escaping `%` and `_`. Plain `like()` keeps each database's rules.
    - `lower()` / `upper()` on columns and JSON paths, e.g. `User.email.lower() == "ada@example.com"`.
    - `order_by(..., nulls="first" | "last")` on queries and set operations (emulated on SQLite and MySQL). `order_by()` also accepts expressions such as `User.name.lower()` or `Item.price / Item.weight`.
  - **Aggregates:**
    - `Count`, `Sum`, `Avg`, `Min` and `Max` expressions.
    - `group_by()`, `having()`, `distinct()`, and `values()`, which returns dicts.
    - Scalar `sum()`, `avg()`, `min()` and `max()`.
    - Results have the same Python type on every database: `Count` is an `int`, `Avg` a full-precision `float` (MySQL would round to 4 decimals), `Sum` an `int` over integer columns, `Min` / `Max` the column's type. `values()` converts model columns as instances do (`datetime`, `bool`, decoded JSON).
  - **Bulk writes:**
    - `Model.bulk_create()` (multi-row `INSERT`; generated ids on PostgreSQL and SQLite 3.35+).
    - `query.update(**values)` and `query.delete()`, which return affected row counts.
  - **Sibling loading:** accessing a relation on one instance of a query result loads it for every instance of that result with one query and caches it on each. A plain `for author in authors: await author.posts` therefore runs 2 queries instead of N+1.
    - Works for `HasMany`, `HasOne` and `BelongsTo`, including nested relations.
    - Siblings are tracked with weak references.
    - Turn it off per query with `query.sibling_loading(False)`.
    - `instance.clear_relation_cache()` forgets cached relations.
  - **Set operations:** `union()`, `union_all()`, `intersect()` and `except_()`.
    - Evaluated strictly left to right on every database.
    - Members can have their own `order_by()` / `limit()`.
    - The result supports `order_by()`, `limit()`, `count()` and `values()`, and can be used as a subquery.
  - **CTEs:** `query.cte("name")` with `from_cte()`, `join(cte)`, `with_cte()` and `cte.select()`.
    - Recursive CTEs (`cte("tree", recursive=True).union_all(...)`) for trees and hierarchies.
    - A CTE read with `from_cte()` hydrates as model instances.
  - **JSON paths:** `Product.attrs["dims"]["w"]` and `Product.attrs["tags"][0]`.
    - Usable in `where()`, `order_by()`, `group_by()`, `select()` / `values()` (decoded into Python values) and aggregates.
    - Comparisons respect JSON types on SQLite, PostgreSQL and MySQL.
    - `== None` matches both a missing key and JSON `null`.
  - **Subqueries and raw SQL:**
    - Subqueries in `in_()` and `not_in()`.
    - `Raw("sql ?", value)` conditions.
    - `Model.raw(sql, params)`.
    - `join(on=Post.author_id == Author.id)` accepts conditions.
- **Pydantic schemas (roadmap phase 8):** `Model.to_pydantic("read" | "create" | "update")` generates Pydantic v2 models from a model's fields, for API request and response bodies.
  - `"read"` validates model instances directly, so it works as a FastAPI `response_model`.
  - `"create"` leaves out an auto-increment primary key.
  - `"update"` makes every field optional for PATCH bodies, but still rejects `null` for non-nullable columns.
  - Defaults, nullability and `VARCHAR(n)` lengths carry over. `include=`, `exclude=` and `name=` customize the schema, and repeated calls return the same class.
  - Install with the new `pydantic` extra: `pip install "lunarphase-orm[pydantic]"`.
- **Request-scoped Unit of Work for ASGI apps (roadmap phase 8):** `lunarphase.integrations.asgi.UnitOfWorkMiddleware` gives each HTTP request its own `UnitOfWork`, for Starlette and any ASGI framework. See [Web Frameworks](docs/en/web-frameworks.md).
  - Tracked changes are committed in one transaction before the response is sent. If the commit fails, the client gets a 500 response instead of the handler's response, and the error is re-raised so the server logs it.
  - 4xx / 5xx responses and exceptions discard the changes. `commit_on=` changes the policy.
  - Changes made while streaming a body or in background tasks are committed when the application finishes.
  - `engine_lifespan(engine)` connects the engine at startup and disconnects it at shutdown.
- **FastAPI integration (roadmap phase 8):** `pip install "lunarphase-orm[fastapi]"`.
  - `lunarphase.integrations.fastapi.setup(app)` adds the request-scoped Unit of Work. It also connects the engine before the application's own lifespan starts and disconnects it afterwards.
  - The `UnitOfWorkDep` dependency gives a handler the request's unit of work.
  - `examples/fastapi_app.py` is a complete CRUD API built with `Model.to_pydantic()` schemas; the test suite runs it.
- **Litestar integration (roadmap phase 8):** `pip install "lunarphase-orm[litestar]"` (Litestar 2.19+), then `Litestar(..., plugins=[LunarPhasePlugin()])`.
  - Adds the request-scoped Unit of Work and provides it as the `uow` dependency.
  - Handlers can return model instances; annotate them with a `to_pydantic()` schema for OpenAPI.
  - The engine is connected before the app's lifespan and startup hooks, and disconnected after its shutdown hooks.
- **Sanic integration (roadmap phase 8):** `pip install "lunarphase-orm[sanic]"` (Sanic 24.6+), then `lunarphase.integrations.sanic.setup(app)`.
  - The unit of work is `request.ctx.uow`. It is committed by response middleware that runs after the app's own, before anything is sent.
  - A failed commit is answered by the app's error handling, so a handler registered for the exception can choose the status. Sanic would otherwise only log errors from response middleware and send the original response.
  - The engine is connected and disconnected with the server, in every worker.
- `get_or_404(Model, pk)` for FastAPI, Litestar and Sanic.
- `Model.bulk_update(objects)` saves the changed columns of many stored instances with the same batched statements, in one transaction (no hooks). `DatabaseEngine.execute_many(sql, param_sets)` runs a statement for many parameter sets (`executemany`).
- **Connection pool settings:** `create_engine(url, pool_size=, pool_min_size=, pool_recycle=, connect_timeout=, connect_args=)` configure the asyncpg / aiomysql pools; `connect_args` passes any other driver option (also to `aiosqlite.connect()`). SQLite accepts and ignores the pool options.
- **Read replicas:** `create_engine(url, replicas=[...])` sends `SELECT` statements outside transactions to the replicas in turn, and everything else to the primary.
  - With `sticky=True` (the default), a task's reads go to the primary once it has written, so a request reads its own writes. `with engine.primary():` forces the primary for a block, and migrations always use it.
  - A replica that cannot be reached is left out for 30 seconds (with a warning), and the read goes to the next replica or the primary.
- **Seeders and factories:** `Factory` subclasses build model instances from a `definition(n)` (`make()`, `make_many()`, `create()`, `create_many()`). A definition value that is another factory creates the related row first.
  - `Seeder` subclasses fill the database and run others with `self.call("Name")`.
  - `lunarphase make:seeder Name` creates `seeders/name.py`. `lunarphase db:seed [--class Name]` runs `DatabaseSeeder` (or the named seeder) in one transaction, so a failing seeder leaves nothing behind.
  - `migrate`, `refresh` and `fresh` take `--seed` / `--seeder Name`. `seed` is an alias of `db:seed`; `--seeders-dir` / `LUNARPHASE_SEEDERS_DIR` set the directory.
- **Many-to-many relations:** `BelongsToMany(Target, through=PivotModel)` (or `through="table"`), for example `Post.tags` and `Tag.posts`.
  - `await post.tags` loads the related rows with one `JOIN` through the pivot table. Sibling loading, concurrent access batching and `with_relations("tags")` work as for the other relations, and rows that several owners share are one instance.
  - `post.tags.attach(*targets, **pivot_values)`, `detach(*targets)` and `sync(targets)` change the pivot rows. They accept instances or keys, skip existing links, fill the pivot model's defaults and clear the cached relation.
  - Pivot columns are found from the pivot's foreign keys, or named with `foreign_key=` / `related_key=` (needed for a model related to itself).
- **Nested eager loading:** `with_relations("posts.comments.author")` loads relations of the related rows, one query per relation and level. Every name in the path is checked when the query is built.
- **Model hooks:** `before_save` / `after_save`, `before_create` / `after_create`, `before_update` / `after_update`, `before_delete` / `after_delete` and `before_restore` / `after_restore`, as plain or `async` methods on a model.
  - An exception in a hook stops the operation. When a model defines an `after_*` hook, the write and its hooks run in one transaction (a savepoint inside an existing one), and the instance is restored when it rolls back.
  - `UnitOfWork.commit()` runs the hooks inside its own transaction. `bulk_create()`, `query.update()` and `query.delete()` run no hooks.
- **Soft deletes:** models that inherit from `SoftDeletes` get a nullable `deleted_at` column. `delete()` sets it instead of removing the row, and every query of the model leaves such rows out (also subqueries and relations).
  - `with_trashed()` / `only_trashed()` on the model or on any query; `restore()` and `force_delete()` on instances and queries; the `trashed` property.
  - `query.delete()` soft-deletes and `query.update()` skips deleted rows.
  - `to_pydantic("create")` / `("update")` leave `deleted_at` out unless it is named in `include=`.
- **Savepoints:** a nested `engine.transaction()` runs as `SAVEPOINT` / `RELEASE SAVEPOINT`, and an exception inside it runs `ROLLBACK TO SAVEPOINT`, on SQLite, PostgreSQL and MySQL.
  - A failed statement inside a nested block (for example a duplicate key) can be caught and the outer transaction continued, also on PostgreSQL, which otherwise refuses every statement after an error.
  - Tasks started inside a transaction share it. When a nested block fails after another task wrote inside it, or while another task's nested block is still open, rolling back to the savepoint would undo that task's work as well. The whole transaction is then rolled back with a `RuntimeError` instead.
- **Migrations detect changed columns** (type, nullability, default) and alter them: `ALTER COLUMN` on PostgreSQL, `MODIFY COLUMN` on MySQL. Downgrades restore the previous definition.
  - Types are compared in a normalized form per database (on SQLite by type affinity), so tables created by migrations or by hand with equivalent types report no changes.
  - Defaults that are SQL expressions (`CURRENT_TIMESTAMP`, `nextval(...)`) are left alone.
  - A `NOT NULL` column without a default is first added as nullable to keep existing rows; the next migration makes it `NOT NULL` once the values are filled in.
  - **SQLite table rebuilds:** SQLite has no `ALTER COLUMN`, so these changes, and changed foreign keys, rebuild the table with SQLite's documented procedure. The rebuild keeps rows, the model's indexes and hand-made indexes.
    - Migration files list the rebuilt tables in `SQLITE_REBUILT_TABLES`. `migrate` / `rollback` turn foreign keys off outside the transaction, so dropping the old table cannot fire other tables' `ON DELETE CASCADE`, and run `PRAGMA foreign_key_check` before committing.
    - Tables used by triggers or views are not rebuilt; a `MigrationWarning` says so.
  - `MigrationDiff.generate_plan()` returns the statements together with the rebuilt tables.
- **Indexes and unique columns:** `unique=True` / `index=True` on fields and `__indexes__ = [Index("a", "b", unique=True), ...]` for composite indexes. Migrations create, drop and recreate them, also on existing tables and on SQLite.
  - Existing indexes are read back from the database, so a repeated `make:migration` finds nothing.
  - Only `ix_` / `uq_` indexes and names declared in models are managed; indexes created by hand are left alone.
  - Unknown columns and JSON columns in an index are rejected when the model class is defined.
- **Type hints:** the package ships a `py.typed` marker, so mypy and pyright use its annotations.
  - The public API is annotated: `await Model.where(...).all()` is `List[Model]`, `first()` is `Optional[Model]`, and `async with UnitOfWork().begin() as uow` gives a `UnitOfWork`.
  - `DatabaseEngine` is exported from `lunarphase` for annotations.
  - A new CI job runs mypy over the package and over `tests/typecheck/usage.py`, which pins the types user code sees.
- **SQL logging:** `create_engine(url, echo=True)` (or `engine.echo = True`) logs every statement with its parameters, plus `BEGIN` / `COMMIT` / `ROLLBACK`. It logs the SQL the driver receives, after placeholder conversion.
  - Statements go to the `lunarphase.sql` logger: `INFO` with `echo`, `DEBUG` otherwise.
  - Output goes to stdout when logging is not configured.
  - The CLI takes `--echo`.
- **Laravel-style migration commands:**
  - `migrate --step`;
  - `rollback --step N` / `--batch N`;
  - `reset`;
  - `refresh` (with `--step N`);
  - `fresh`, which drops every table and migrates. It asks for confirmation, or needs `--force` without a terminal.
  - `status` shows each migration's batch.
  - The Laravel names `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh` and `migrate:status` work as aliases.
  - Before a rollback, every file involved is checked, so a missing file stops it before anything is reverted.
- **Foreign key constraints:** `ForeignKeyField(Target, on_delete="CASCADE" | "SET NULL" | "RESTRICT" | "NO ACTION")` is a column holding another model's primary key. Migrations create a `FOREIGN KEY` constraint for it, so the database rejects references to missing rows and applies `ON DELETE` on SQLite, PostgreSQL and MySQL.
  - PostgreSQL and MySQL: `ALTER TABLE ... ADD CONSTRAINT` after the tables are created. Models can be listed in any order and can reference each other in cycles. MySQL ignores `REFERENCES` written in a column definition, so a separate constraint is required there.
  - SQLite: the reference is part of the column definition, because SQLite cannot add constraints later.
  - Migrations read the existing constraints from the database. They add, change (drop + add) or drop them as the models change, and running `make:migration` again finds nothing to do. On SQLite, changing the constraint of an existing column rebuilds the table (see below).
  - `BelongsTo`, `HasMany` and `HasOne` find the `ForeignKeyField` that points at the related model when `foreign_key=` is omitted, and raise a clear error when there are several.
  - `Model.to_pydantic()` types the column like the referenced key.
- `mysql` and `postgres` extras, e.g. `pip install "lunarphase-orm[postgres]"`. The `mysql` extra also installs `cryptography`, which MySQL 8's default authentication needs without TLS. Missing-driver errors now point to these extras.

- `DatabaseEngine.fetch_rows(sql, params)` returns `(column_names, rows)` with the driver's index-accessible rows. Custom engines inherit a default implementation built on `fetch_all()`.

### Fixed

- A model inheriting from an abstract base (`__abstract__ = True`) and declaring its own primary key also got the automatic `id` key from the base, so migrations generated a table with two primary keys, which every database rejects. Abstract bases no longer get an automatic `id`, and a declared key replaces an inherited automatic one.
- On MySQL, a string default containing a backslash was written without escaping it, so the column's default differed from the model's (MySQL treats `\` as an escape character in string literals).
- `UnitOfWork.commit()` stopped tracking loaded instances although they stayed in the identity map. A change made after a commit inside `async with uow.begin():` was therefore silently lost when the block ended. Instances now stay tracked after `commit()` and `rollback()`, and instances inserted by a commit are tracked too.
- A JSON `null` behaved like a regular value on PostgreSQL and MySQL. It is now SQL NULL on every database, like a missing key and like SQLite already did. Before the fix:
  - `~(Product.attrs["rank"] > 2)` matched rows whose `rank` was `null`;
  - `GROUP BY` and `ORDER BY` separated `null` from missing keys;
  - MySQL's `LIKE` could match the text `"null"`.
  Found by the extended fuzz tests.
- On PostgreSQL and MySQL, a `?` inside a string literal, quoted identifier or comment was treated as a placeholder. For example, `Raw("note = 'why?'")` became `note = 'why$1'`, which corrupted the literal and shifted the parameters.

### Removed

- The Rust classes `StateTracker`, `QueryCompiler` and `BatchAggregator`, which the ORM no longer used (see BENCHMARK.md). The compiled extension now contains only `SchemaDiffEngine`.
- `lunarphase.core.state` (`PyStateTracker`, `RustStateTracker`, `HAS_RUST_CORE`, `create_state_tracker`), and `RustQueryCompiler` / `HAS_RUST_COMPILER` in `lunarphase.core.model` and `lunarphase.query.builder`.
- The unused `pydantic` dependency. It is now an optional extra: `pip install "lunarphase-orm[pydantic]"`.

### CI

- New job "Benchmarks vs other ORMs": `benchmarks/compare_orms.py` runs the same workloads with LunarPhaseORM, SQLAlchemy 2.1 and Tortoise ORM 1.1 (pinned in `benchmarks/requirements-compare.txt`) and with hand-written `aiosqlite` statements, and shows the table on the run's summary page. It reports numbers and never fails because of them. Results are in BENCHMARK.md.
- Integration tests against live MySQL 8.4 and PostgreSQL 17 servers. The job runs the whole suite, so the query fuzz tests and the cross-dialect tests also run against both servers.
- A web integrations job tests Pydantic, FastAPI, Starlette, Litestar and Sanic in two configurations: Python 3.9 with the minimum framework versions, and Python 3.13 with the newest releases. Skipped tests fail the job, so a framework that fails to install cannot pass unnoticed. The framework test dependencies moved to a new `test-integrations` extra.
- Differential fuzz tests of the query compiler on SQLite, MySQL and PostgreSQL. They check random queries against a Python model of SQL semantics, including three-valued logic and each dialect's NULL ordering and case rules. The queries cover `WHERE`, `ORDER BY`/`LIMIT`/`OFFSET`, `GROUP BY`/`HAVING` and set operations, over int, float, text, datetime, boolean and JSON-path values, and check the Python types of results.
- The release workflow works on current GitHub runners: Python 3.9 is no longer available on `ubuntu-latest`, and the `macos-14` image was retired.
- Before publishing, the release workflow checks every distribution with `twine check` and installs the Linux wheel on Debian 11 for a smoke test.
- Publishing uses PyPI trusted publishing instead of an API token.
- A docs job builds the documentation with `mkdocs build --strict`, so a broken link or a missing example file fails CI.

### Documentation

- The documentation is in English and Indonesian, page for page (language switch in the header). Translated guides keep the English heading ids, so a link to a section works in both languages.
- A new tutorial teaches LunarPhaseORM step by step by building a small blog, in ten chapters: first program and `async`/`await`; models and migrations; create/read/update/delete; finding data; relations and the N+1 problem; changing models (a new column, many-to-many tags, `rollback`); transactions and the Unit of Work; a FastAPI web API; factories, seeders and API tests with pytest; and going to production (PostgreSQL/MySQL, configuration, deployments, connection pools, a checklist). Every chapter explains each line, lists common mistakes with their exact error messages, and compares with Laravel, Django and SQLAlchemy.
- The tutorial's programs and their printed output come from `docs_src/tutorial/`, which `tests/test_docs_examples.py` runs step by step, so the docs cannot drift from the library. The web API chapter runs in the integrations job, with both the minimum and the newest framework versions.
- A new home page for newcomers. The previous overview's module table moved to Core Architecture.
- A "How it works" page with diagrams (from a query to SQL and back, the life of an object, loading strategies, the Unit of Work, engines, migrations), and a glossary.
- The guides were rewritten and reorganised by task: Connecting to a database, Models and fields, Querying, Relations, Transactions and the Unit of Work, Migrations, seeders and the CLI, Web frameworks, Database differences. They fix outdated statements (column type changes are detected; a renamed field becomes a dropped and an added column; tables of removed models are kept; table names are the class name plus `s`) and document hand-written migrations, raw SQL through the engine, and PgBouncer.
- "Coming from" pages map Laravel (Eloquent, Artisan), Django and SQLAlchemy (with Alembic) to LunarPhaseORM, marking what is not available yet.
- A FAQ with troubleshooting for the most common error messages.
- The cheat sheet was rewritten; its snippets come from `docs_src/reference/cheatsheet.py`, which the test suite runs.
- The pages moved from `docs/` to `docs/en/`; their URLs did not change.

## [0.2.0] - 2026-11-30

This release fixes the problems found in an audit of 0.1.4. Several documented features did not work (eager loading, auto-batching, atomic Unit of Work commits, the migration CLI), and some bugs silently lost data or produced invalid SQL. Fixing them required breaking changes; see **Upgrading from 0.1.x** below.

### ⚠️ Breaking changes and upgrade guide

- **An engine must be configured before running queries.** `get_engine()` used to create a throwaway in-memory SQLite database when none was configured, so data could silently disappear. It now raises `RuntimeError`.
  *Upgrade:* call `create_engine(url)` (or `set_engine(engine)`) at startup. CLI users pass `--database-url` or set `LUNARPHASE_DATABASE_URL`.
- **`QueryBuilder` is immutable.** Every chained call returns a new builder; the original is unchanged (previously `q.first()` permanently added `LIMIT 1` to `q`).
  *Upgrade:* reassign when building queries step by step: `q = q.where(...)`.
- **Invalid input raises instead of being ignored:**
  - `Model(...)` raises `TypeError` for unknown fields.
  - `create_engine()` raises `ValueError` for unsupported URL schemes. They were previously treated as an SQLite file path.
  - `where()` positional arguments must be expressions such as `User.age > 18`.
  - `with_relations()` raises `ValueError` for unknown relation names.
- **Query input is validated to prevent SQL injection:**
  - `select()` and `order_by()` accept column names (`"name"`, `"users.name"`, `"*"`) or field descriptors; raw expressions such as `"COUNT(*)"` are rejected.
  - The `order_by()` direction must be `"asc"` or `"desc"`.
  - `limit()`, `offset()` and `paginate()` require non-negative integers.
  - `join()` only accepts standard join types.
- **`JSONField` values are serialized automatically.** Assign Python objects (`dict`, `list`, ...). They are stored as JSON text and decoded when loaded, and rows written as JSON text by 0.1.x decode as well.
  *Upgrade:* stop calling `json.dumps()` yourself; a pre-serialized string would now be stored as a JSON string.
- **`DateTimeField` and `BooleanField` return Python types.** They now return `datetime` and `bool`, instead of SQLite's raw strings and `0`/`1`. On SQLite, datetimes are stored as `YYYY-MM-DD HH:MM:SS[.ffffff]`.
- **Generated migrations can contain `DROP COLUMN`** for columns that no longer exist on the model. Review migration files before running them. On SQLite, `DROP COLUMN` requires SQLite 3.35 or newer. A `NOT NULL` field without a default is added to an existing table as nullable.
- **`lunarphase make:migration` requires `--models`** (or `LUNARPHASE_MODELS`). It previously diffed an empty model list and never produced a migration. The CLI now exits with `2` for configuration errors and `1` for failed commands.
- **Unit of Work semantics changed:**
  - Inside `async with uow.begin():`, instances loaded by queries are tracked, and if modified they are saved on commit.
  - `rollback()` reverts unsaved changes on tracked instances.
  - Commits write rows in registration order.
- **Custom engines** (subclasses of `DatabaseEngine`) must:
  - accept the new `pk_name` keyword in `execute_insert(sql, params=(), pk_name="id")`;
  - implement `_begin()` if they need `transaction()`.

### Added

- `engine.transaction()`: an async context manager that runs the enclosed queries atomically on one pinned connection. Nested calls join the outer transaction.
- Engines are async context managers: `async with create_engine(url) as engine: ...`.
- Eager loading (`with_relations()`) for `HasOne` and `BelongsTo` relations.
- `Model.select()`, `Model.order_by()` and `Model.with_relations()` shortcuts.
- `Model.discard_changes()` reverts unsaved attribute changes.
- `save()` and `delete()` accept an explicit `engine=` argument.
- Identity map integration: inside `uow.begin()`, every row maps to one shared instance.
- CLI options `--database-url`, `--models`, `--migrations-dir` and the matching environment variables `LUNARPHASE_DATABASE_URL`, `LUNARPHASE_MODELS`, `LUNARPHASE_MIGRATIONS_DIR`.
- `lunarphase status` lists pending migrations as well as applied ones.
- `__abstract__ = True` marks base models that get no table.
- Field hooks `get_default()`, `to_db()`, `from_db()` and `db_type()` for custom field types.
- `LUNARPHASE_DISABLE_RUST=1` forces the pure-Python implementations, which is useful for debugging and for parity tests.
- A `test` extra: `maturin develop --extras test` installs the test dependencies.

### Fixed

- Scripts and test runs no longer hang on exit when an SQLite engine was never disconnected. aiosqlite ≥ 0.22 runs connections on non-daemon threads.
- `save()` inserts rows whose primary key is set explicitly (`Tag.create(code="py")`, `User.create(id=5)`); they were silently skipped. After `delete()`, `save()` inserts the row again.
- Relations loaded with `with_relations()` are served from memory instead of being queried again.
- Concurrent relation accesses (e.g. `asyncio.gather(*(a.posts for a in authors))`) are batched into a single `IN (...)` query.
- `JSONField` values can be saved; dicts previously raised `ProgrammingError`.
- Dirty tracking detects in-place mutation (`user.meta["k"] = 2`) and type changes (`26` → `"26"`), with identical results from the Rust and Python implementations.
- Unit of Work commits are atomic. After a failed commit, in-memory objects are restored (generated ids reset to `None`) and the commit can be retried.
- Queries:
  - `where(field=None)` and `Field == None` compile to `IS NULL`. They previously compiled to `= NULL`, which is always false, or to `IS ?`, which is invalid on Postgres.
  - An empty `IN` list produces valid SQL.
  - `OFFSET` without `LIMIT` works on SQLite and MySQL.
- Migrations:
  - Column order in generated `CREATE TABLE` statements is deterministic.
  - Non-integer primary keys keep their type.
  - `DEFAULT` values are emitted.
  - Postgres gets `TIMESTAMP` and `DOUBLE PRECISION` column types.
  - Each migration runs in a transaction.
  - Connection errors during schema introspection are reported instead of being treated as "table does not exist".
- Model subclasses inherit a custom primary key instead of getting an extra `id` column, and parent field descriptors keep pointing at the parent table.
- Callable defaults are called per instance, and mutable defaults (`[]`, `{}`) are no longer shared between instances.
- Postgres inserts return the model's real primary key (it was hard-coded to `id`).
- Database URLs are parsed with `urllib`: `mysql+aiomysql://`, `postgresql+asyncpg://` and percent-encoded credentials work. MySQL URLs that the old pattern could not parse no longer silently fall back to `root@localhost`.
- A literal `%` in SQL no longer breaks MySQL queries.
- `DeferredAutoBatcher` no longer caches results forever and works across event loops.

### Changed

- The Rust `StateTracker` stores snapshots as Python objects and compares with `==`. In the bundled benchmark it is about 3.3× faster than the Python implementation.
- WHERE clauses use table-qualified column names (`users.age > ?`).
- SQLite connections use autocommit with explicit `BEGIN`/`COMMIT` for transactions.

### CI

- Fixed the test workflow. It had never passed, because `maturin develop` requires a virtualenv and the async test dependencies were missing.
- The suite runs with both the Rust extension and the pure-Python fallback, on Ubuntu and macOS, Python 3.9–3.14.
- New `rust-lint` job (`cargo fmt --check`, `cargo clippy -D warnings`).

## [0.1.4] - 2026-10-13

### Changed

- Pinned `pyo3` back to 0.22.6 (reverting the 0.29.0 upgrade from 0.1.3).

### Documentation

- Added benchmark metrics to the relations and batching documentation.

## [0.1.3] - 2026-08-19

### Added

- MkDocs documentation site with multilingual search, with expanded guides (getting started, models and fields, query builder, migrations).

### Fixed

- CLI migration commands close the engine connection when they finish.

### Changed

- Upgraded `pyo3` to 0.29.0.
- The PyPI publish workflow is no longer triggered by tags and skips already-published files.

## [0.1.2] - 2026-08-17

### Fixed

- Wheel packaging of subpackages.
- Generic typing compatibility with Python 3.9–3.14.

## [0.1.1] - 2026-08-17

### Changed

- `QueryBuilder` supports generic types; forward references use postponed annotations.
- PyPI publish workflow updates.

## [0.1.0] - 2026-08-15

### Added

- Initial release:
  - Async ORM core with model field descriptors and a fluent query builder.
  - SQLite, MySQL and PostgreSQL engines.
  - Relationship descriptors with deferred batching.
  - Unit of Work.
  - CLI migrations.
- Rust core (`_lunarphase_rs`): `StateTracker`, `QueryCompiler`, `BatchAggregator`, `SchemaDiffEngine`.
- Benchmarking suite.
- GitHub Actions workflows for CI and PyPI publishing.

[Unreleased]: https://github.com/LunarPy-Labs/LunarPhaseORM/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/LunarPy-Labs/LunarPhaseORM/compare/v0.1.4...v0.2.0
[0.1.4]: https://github.com/LunarPy-Labs/LunarPhaseORM/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/LunarPy-Labs/LunarPhaseORM/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/LunarPy-Labs/LunarPhaseORM/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/LunarPy-Labs/LunarPhaseORM/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/LunarPy-Labs/LunarPhaseORM/releases/tag/v0.1.0
