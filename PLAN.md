# Plan for the Next Update

Written on 2026-12-02, after roadmap phase 9 (production readiness) was finished on the local branch `feat/phase9-v1.0`. None of the features below exist yet; each was checked against the code. The notes under **How** are starting points, not final designs.

Effort: **S** about a day, **M** a few days, **L** a week or more.

---

## 0. Before the next release

Decided on 2026-12-16: phases 7, 8 and 9 are released together as **1.0.0**, with the deprecated Rust classes removed and Python 3.9 still supported.

- [x] Bump the version to 1.0.0 (`pyproject.toml`, `Cargo.toml`, `Cargo.lock`, `lunarphase/__init__.py`, CHANGELOG heading).
- [x] Push `feat/phase8-integrations` and `feat/phase9-v1.0`.
- [ ] Open the pull request(s) to `main` and watch the CI jobs that have never run on GitHub: `integrations`, `typecheck`, `benchmarks` and `docs`, plus the packaging check of the publish workflow.
- [ ] Merge, then create the GitHub release `v1.0.0` on `main`: it runs the publish workflow, the first run with trusted publishing. Watch it.
- [ ] Delete the `PYPI_API_TOKEN` secret; publishing uses the trusted publisher now.
- [ ] After the release: `SECURITY.md` and the dependency audits from 11.5, about half a day.
- **Semver from now on:** breaking changes need 2.0. Items below that say "before 1.0" now mean: make it opt-in or warn first in 1.x, and change the default in 2.0.

---

## 1. Data correctness in production

### 1.1 `after_commit` hooks — S

- **Why:** `after_save` and the other hooks run *inside* the transaction. If a hook sends an email and the transaction later rolls back, the email went out for a row that never existed. Django (`transaction.on_commit`) and Laravel (`afterCommit`) solve this.
- **How:**
  - `engine.on_commit(callback)` stores the callback on the current `_Transaction`. Callbacks run after the outermost `COMMIT` and are dropped on rollback.
  - A savepoint that rolls back drops the callbacks registered inside it. Outside a transaction, the callback runs immediately.
  - Add model hooks `after_commit` / `after_rollback` built on it.

### 1.2 Upsert, `first_or_create()`, `update_or_create()` — M

- **Why:** imports and synchronisation need "insert or update" without race conditions.
- **How:** `Model.upsert(rows, conflict=["email"], update=["name"])`.
  - SQLite 3.24+ and PostgreSQL: `ON CONFLICT (...) DO UPDATE SET col = excluded.col`.
  - MySQL: `ON DUPLICATE KEY UPDATE`, with the `AS new` row alias (8.0.19+), since `VALUES()` is deprecated.
  - The conflict columns must have a unique index. Check it against `model_indexes()`.
  - `first_or_create()` can retry inside a savepoint when a concurrent insert wins.

### 1.3 Optimistic locking — S

- **Why:** two requests editing the same row silently overwrite each other.
- **How:**
  - A `VersionField()` column makes `save()` run `UPDATE ... SET version = version + 1 WHERE id = ? AND version = ?`, and raise `StaleObjectError` when no row matched.
  - `bulk_update()` needs row counts per statement:
    - the SQLite `executemany` row count is the total;
    - asyncpg's `executemany` returns none, so use one `UPDATE ... FROM (VALUES ...) RETURNING id` on PostgreSQL;
    - the MySQL `CASE` statements report matched rows (the `FOUND_ROWS` flag is set).

---

## 2. Performance (continuing the batched UPDATEs)

### 2.1 Batch INSERTs and DELETEs in `UnitOfWork.commit()` — S

- **Why:** commit still inserts and deletes one object at a time; updates are batched since `49b6c2c`.
- **How:**
  - Inserts reuse the multi-row `INSERT ... RETURNING` of `bulk_create()` on PostgreSQL and SQLite 3.35+.
  - MySQL cannot return generated ids for multi-row inserts: with MySQL 8's default `innodb_autoinc_lock_mode = 2`, the ids are not guaranteed to be consecutive. Keep one-by-one inserts there.
  - Deletes become `DELETE ... WHERE pk IN (...)` per model, and soft deletes become one `UPDATE ... SET deleted_at`.
  - Models with hooks or their own `save()` / `delete()` stay one by one, as with updates.

### 2.2 Batched primary-key lookups — S

- **Why:** concurrent lookups (`asyncio.gather`, GraphQL resolvers) each run a query.
- **How:**
  - `Model.find(pk)` returns `Optional[Model]` and `Model.find_or_fail(pk)` raises, like Laravel.
  - They use `DeferredAutoBatcher` with the same scope as relations (transaction and unit of work), so concurrent calls become one `WHERE pk IN (...)`.
  - Inside a unit of work, check the identity map first: no query at all.
- Sequential lookups in a loop stay one query each; the N+1 detector (3.3) points them out.

### 2.3 Large results: `stream()`, `chunk()`, `cursor_paginate()` — M

- **Why:** `all()` keeps every row in memory, so exporting millions of rows needs streaming. Offset pagination gets slow on deep pages.
- **How:**
  - `async for user in User.query().stream()` uses server-side cursors:
    - asyncpg `conn.cursor()` (inside a transaction);
    - aiomysql `SSCursor`;
    - `fetchmany` on SQLite's worker thread.
  - `chunk(1000)` pages by key (`WHERE id > last ORDER BY id LIMIT n`): portable and safe while rows are written.
  - `cursor_paginate()` returns an opaque cursor that encodes the `ORDER BY` values (keyset pagination), for APIs.

---

## 3. Developer experience

### 3.1 Typed fields (PEP 681) — M

- **Why:** `user.age` is typed `Any`, so editors cannot catch `user.agee` or `User(nmae=...)`. SQLAlchemy has `Mapped[int]`; Tortoise has nothing comparable.
- **How:**
  - `FieldDescriptor(Generic[T])` with `__get__` overloads: the class returns the field, an instance returns `T`.
  - `@dataclass_transform(field_specifiers=(...))` on `ModelBase`, from `typing_extensions` for Python 3.9.
  - Nullability via overloads on `nullable: Literal[True] / Literal[False]`, so the type is `Optional[str]` or `str`.
  - Check with mypy and pyright; extend `tests/typecheck/usage.py`.

### 3.2 pytest plugin `lunarphase.testing` — M

- **Why:** fast, isolated database tests without hand-written setup; like Laravel's `RefreshDatabase`.
- **How:**
  - Registered through the `pytest11` entry point.
  - A `lunarphase_db` fixture runs each test inside a transaction that is rolled back. Code under test that opens its own transactions gets savepoints, which already works.
  - `assert_queries(n)` counts statements through the `lunarphase.sql` logger.
  - Factories reset their sequences per test.

### 3.3 Detector for the remaining N+1 patterns — M

- **Why:** sibling loading removes most N+1 queries, but `first()` / `find()` inside a loop still slips through.
- **How:**
  - Off by default: `create_engine(..., warn_n_plus_one=True)`.
  - Count identical SQL texts per task (contextvar). Past a threshold, warn with the first stack frame outside `lunarphase`, for example: "the same query ran 50 times from app.py:12; use where(id__in=...)".

### 3.4 Global and local scopes — M

- **Why:** reusable filters (`Post.published()`) and multi-tenancy (`tenant_id` added to every query).
- **How:**
  - Generalise the soft-delete condition in `QueryBuilder._effective_where()` into a list of global scopes, with `without_scopes()` / `without_scope(name)`.
  - Local scopes: an `@scope` decorator that turns a function of the query into a chainable method.
  - Soft deletes become one global scope.

### 3.5 `lunarphase shell` and `make:models --from-db` — S to M

- **Why:** a quick async REPL (like `tinker`); adopting the ORM on an existing database (like Django's `inspectdb`).
- **How:**
  - `shell`: `code.InteractiveConsole` compiling with `ast.PyCF_ALLOW_TOP_LEVEL_AWAIT`, with the engine and the `--models` modules preloaded.
  - `make:models`: read columns, foreign keys and indexes with `SchemaExtractor` / `extract_columns()` and write model classes with `ForeignKeyField` and `__indexes__`. Map database types back to field types per dialect (the reverse of `canonical_type()`).

---

## 4. Observability — S to M

- **Slow query log:** `create_engine(..., slow_query_ms=200)` logs statements slower than that, with the caller's file and line (first frame outside `lunarphase`).
- **`Server-Timing` header:** the ASGI / framework middleware collects the query count and database time per request (contextvar) and adds `Server-Timing: db;dur=12.3;desc="5 queries"`, which browser DevTools show.
- **OpenTelemetry:** an optional `otel` extra that emits a span per statement (`db.system`, `db.statement` without parameter values).

---

## 5. Production-safe migrations — M

- **`migrate --pretend`:** print the SQL of pending migrations without running it. Run `upgrade()` against a recording engine.
- **Migration linter at `make:migration`:**
  - warn about `DROP COLUMN`;
  - warn about `NOT NULL` on large tables;
  - warn about index builds that lock writes, suggesting `CREATE INDEX CONCURRENTLY` on PostgreSQL. It cannot run inside a transaction, so migrations need an `ATOMIC = False` flag the runner honours.
- **`schema:dump`:** write the current schema to one SQL file and start new databases from it plus the newer migrations. This squashes long histories, as Laravel does.

---

## 6. Strategic decision: the role of Rust

- **Measured facts:** the Rust classes did not speed up the hot paths, because crossing the FFI boundary cost more than the work (BENCHMARK.md, section 3). Only `SchemaDiffEngine` is still used, and it has a Python twin (`migrations/diff.py: diff_table`). `StateTracker`, `QueryCompiler` and `BatchAggregator` were removed in 1.0.0.
- **Options:**
  - **A. Keep as is.** Wheels per platform, built with maturin.
  - **B. Pure-Python package; Rust as an optional extra.** It installs anywhere without a compiler (Alpine/musl, Windows ARM, PyPy), and releases avoid the manylinux and runner problems seen in 0.2.0. Needs a pure-Python build backend for the main package and a separate package for the extension.
  - **C. Remove Rust.** Simplest; changes the project's "Python & Rust" identity.
- **Roadmap phase 6** (native Rust drivers with `sqlx`) should be re-evaluated for the same reason. asyncpg is already C-accelerated, and results would still cross into Python objects.
- **A possible use:** decrypting a 1000-row result with two encrypted columns costs about 1.7 ms in Python (10.9), mostly per-call overhead. Decrypting a whole result in one Rust call crosses the FFI boundary once, so it could pay off where the old classes did not. Measure before counting on it.
- Decide before 1.0.

---

## 7. Ideas from other ORMs

Compared with Laravel, Django, Rails, Prisma and SQLAlchemy on 2026-12-02. One finding supports the current design: Laravel 12.8 added `automaticallyEagerLoadRelationships()`, which loads a relation for every model of a result. That is the same idea as sibling loading, which LunarPhaseORM has on by default. It is worth saying so in the README.

### 7.1 Missing field types — M (highest priority of this section)

- **Why:** money can only be stored in `FloatField` today, and floats cannot hold amounts exactly (`0.1 + 0.2 != 0.3`). UUIDs, enums and dates are in almost every application.
- **How:**
  - `DecimalField(max_digits, decimal_places)`:
    - `DECIMAL(p, s)` on PostgreSQL and MySQL; values come back as `Decimal`, including `SUM()`.
    - On SQLite, `NUMERIC` keeps arithmetic but holds about 15 significant digits (Django's choice); `TEXT` keeps every digit but breaks ordering and `SUM()`. Decide, and document the limit.
  - `UUIDField`: `UUID` on PostgreSQL, `CHAR(36)` on MySQL and SQLite.
    - A `uuid7` default (`uuid.uuid7` on Python 3.14+, a small fallback before that) also works as a primary key.
    - The insert path must then not rely on `lastrowid`.
  - `EnumField(MyEnum)` stores `.value` in a `VARCHAR`, plus an optional `CHECK` constraint that migrations update when members change. Values come back as enum members.
  - `DateField`, `TimeField`, `TextField` (unbounded) and `BinaryField` (`BYTEA` / `BLOB`).
  - For every new type, extend `to_pydantic()`, `canonical_type()` in `migrations/columns.py`, the dialect consistency tests and the fuzz tests.

### 7.2 Automatic timestamps — S

- **Why:** almost every table has `created_at` / `updated_at`.
- **Reference:** Laravel `$timestamps`, Rails.
- **How:**
  - A `Timestamps` abstract base, like `SoftDeletes`, set in the insert and update paths in UTC (`_utc_now()`). `bulk_update()` and `query.update()` set `updated_at` too.
  - `touch()` updates only `updated_at`.
  - `__touches__ = ["post"]` updates the parent's `updated_at` when a child changes, like Laravel's `$touches`.

### 7.3 Row locking — S

- **Why:** `FOR UPDATE SKIP LOCKED` makes a safe job queue in the database itself.
- **Reference:** Django `select_for_update`, Laravel `lockForUpdate`.
- **How:**
  - `query.for_update(skip_locked=False, nowait=False)` and `for_share()`, on PostgreSQL and MySQL 8. Raise when used outside a transaction.
  - SQLite has no row locks: document that a write transaction locks the whole database.
  - Replica routing already sends locking reads to the primary.

### 7.4 Relation aggregates and existence filters — M

- **Why:** list pages and dashboards count or filter by relations without loading them.
- **Reference:** Laravel `withCount` / `whereHas`, Django `annotate(Count(...))`.
- **How:**
  - `with_count("posts")`, `with_sum("orders", "total")` (and avg / min / max) become correlated subqueries. Their results land on the instance (`author.posts_count`); the hydrator must keep these extra columns (today it ignores non-field columns).
  - `where_has("posts", Post.views > 100)` and `doesnt_have("comments")` become `EXISTS`, with dotted paths (`"posts.comments"`) and `BelongsToMany` through the pivot.
  - The soft-delete scope applies inside the subqueries.

### 7.5 Inverse relations — S

- **Why:** after `author.posts` is loaded, `post.author` should not query again.
- **Reference:** Laravel `chaperone()`.
- **How:** when `HasMany` / `HasOne` loads children, set the cache of the child's `BelongsTo` that points back with the same foreign key. Find it automatically, or let the relation name it with `inverse="author"`. The parent and its children then reference each other; Python's garbage collector handles such cycles.

### 7.6 Nested relations in one query — L

- **Why:** a tree such as `posts.comments.author` costs one round trip per level today. On a networked database, one query for the whole tree can be much faster.
- **Reference:** Prisma `relationLoadStrategy: "join"` (lateral joins + JSON aggregation).
- **How:**
  - `with_relations("posts.comments", strategy="join")`.
    - PostgreSQL: `LEFT JOIN LATERAL (SELECT COALESCE(json_agg(...), '[]') ...)`.
    - MySQL 8: a correlated `JSON_ARRAYAGG(JSON_OBJECT(...))`.
    - SQLite: `json_group_array(json_object(...))`.
  - Convert the JSON values back with each field's `from_db()`; datetimes and booleans arrive as JSON text and numbers.
  - Prisma notes that the old strategy is sometimes faster. Measure on networked databases and keep the current strategy as the default unless the new one clearly wins.

### 7.7 Compiled query cache — M

- **Why:** in our benchmark, building and compiling a query takes about 12 µs of a 40 µs lookup by primary key.
- **Reference:** SQLAlchemy 1.4+ SQL compilation caching.
- **How:**
  - Cache the SQL text by the query's shape (model, AST structure without literal values, dialect) in an LRU, and only extract the parameters per call.
  - The shape must include `IN` list lengths and whether a value is `None` (`IS NULL` instead of `= ?`).
  - Prototype first; the estimated gain is about 25% on lookups.

### 7.8 Encrypted columns — M

- **Why:** national ID numbers, phone numbers and tokens should not be readable in a database dump.
- **Reference:** Rails `encrypts`.
- **How:** expanded in [section 10](#10-encryption). It replaces the first idea written here (one key list in `create_engine()`, values stored as base64 text, AES-SIV for lookups) with:
  - envelope encryption with keys per owner, stored as binary (10.3);
  - blind indexes for lookups (10.4);
  - crypto-shredding (10.5).

### 7.9 Normalisation and validation on save — S to M

- **Why:** reject or tidy bad data before it reaches the database.
- **Reference:** Rails `normalizes` and validations, Ecto changesets.
- **How:**
  - Field options `normalize=str.lower`, `pattern=`, `choices=` and `validators=[...]`, run in the save path before `INSERT` / `UPDATE`.
  - A `ValidationError` lists every failing field.
  - Could reuse the generated Pydantic schema (`to_pydantic("create")`).

### 7.10 Change history — M to L

- **Why:** audits and compliance need "who changed what, when".
- **Reference:** django-simple-history, Rails PaperTrail.
- **How:**
  - `__history__ = True` makes migrations create `<table>_history` (the model's columns plus `history_id`, `history_action`, `history_at`, `history_by`).
  - Built-in hooks insert a version inside the same transaction. `history_by` comes from a contextvar the web middleware can set.
  - `await post.history()` lists the versions.
  - A hash chain that makes changes to the history detectable is in 10.7.

### 7.11 Composite primary keys — L

- **Why:** pivot tables without an extra `id`, and existing tables that have no single key.
- **Reference:** Django 5.2 `CompositePrimaryKey`, Rails 7.1.
- **How:**
  - `__primary_key__ = ("post_id", "tag_id")`.
  - Identity-map keys become tuples, `_pk_for_where()` and the cached SQL use several columns, and migrations write `PRIMARY KEY (a, b)`.
  - Foreign keys to a composite key can wait, as Django did at first.

### 7.12 Several databases — M

- **Why:** logs, analytics and transactional data in separate databases.
- **Reference:** Django database routers, Laravel `$connection`.
- **How:**
  - Named engines (`create_engine(url, name="analytics")`), `__database__ = "analytics"` on a model, and `query.using("analytics")`.
  - Transactions stay per engine.
  - Migrations take `--database`.
  - Builds on the replica routing.

### 7.13 Prunable models — S

- **Why:** delete stale rows on a schedule, for example soft-deleted rows older than 30 days or expired sessions.
- **Reference:** Laravel `Prunable` / `MassPrunable`.
- **How:**
  - A `prunable()` classmethod returns the query.
  - `lunarphase model:prune [--pretend]` deletes in chunks (see 2.3), either per instance (hooks run) or with one `DELETE` per chunk (mass mode).

### 7.14 Realtime change feed (PostgreSQL) — L

- **Why:** push changes to websockets and invalidate caches; `async for` fits an async ORM naturally.
- **Reference:** the pattern behind Supabase Realtime (`LISTEN` / `NOTIFY`).
- **How:**
  - `__notify__ = True` makes migrations create a trigger that runs `pg_notify('lunarphase_posts', ...)` with the operation and the primary key. Payloads are limited to 8000 bytes, so send keys, not rows.
  - `async for event in Post.changes()` listens with asyncpg's `add_listener` on a dedicated connection, and reconnects when it drops.

### References

- [Prisma: choosing the join strategy](https://www.prisma.io/blog/prisma-orm-now-lets-you-choose-the-best-join-strategy-preview) and [relation queries](https://www.prisma.io/docs/orm/prisma-client/queries/relation-queries)
- [Laravel: Eloquent relationships](https://laravel.com/docs/eloquent-relationships) (`chaperone`, `withCount`, `whereHas`) and [Laravel 12.8.0](https://laravel-news.com/laravel-12-8-0) (automatic eager loading)
- [Django 5.2 release notes](https://docs.djangoproject.com/en/5.2/releases/5.2/) (`CompositePrimaryKey`)
- [Rails: Active Record Encryption](https://guides.rubyonrails.org/active_record_encryption.html)

---

## 8. Ideas no other ORM has

Each idea was checked against other ORMs and tools on 2026-12-02. "Status" says what was found. Two ideas turned out to exist already and are listed at the end, not planned.

### 8.1 Portability checker and portable mode — M

- **Status:** no ORM found that warns about this. Django ticket #13312, about NULL ordering differing between databases, has been open for 16 years; the fix is always left to the developer.
- **Why:** a query can return different rows, or rows in a different order, on SQLite, PostgreSQL and MySQL. Developers who use SQLite locally and PostgreSQL in production only find out in production.
- **How:**
  - The rules already exist: [docs/en/database-differences.md](docs/en/database-differences.md) and the Python model of SQL semantics in the fuzz tests (`tests/test_query_fuzz.py`: three-valued logic, NULL order and case rules per dialect).
  - Check the query AST when it is compiled:
    - `create_engine(..., portability="warn")` raises a `PortabilityWarning` with the caller's file and line;
    - `"strict"` raises an error instead.
  - First rules:
    - `order_by()` on a nullable column without `nulls=`;
    - `like()` / `==` on text (case rules, MySQL's trailing-space handling);
    - `LIMIT` without `ORDER BY`;
    - boolean and mixed-type ordering.
  - `portable=True` goes further and compiles the portable form (explicit NULL ordering, case-sensitive comparisons), so results are identical on all three databases.
  - Test: run the fuzz suite with `portable=True` and require identical results on SQLite, MySQL and PostgreSQL.

### 8.2 Index advisor that writes the model code — M

- **Status:** not verified. Standalone index advisors exist for PostgreSQL; the new part is suggesting the change to the model, which `make:migration` then turns into a migration.
- **How:**
  - In development, run each new query shape once with `EXPLAIN`, sharing the fingerprint of 7.7:
    - PostgreSQL: `EXPLAIN (FORMAT JSON)`;
    - MySQL: `EXPLAIN FORMAT=JSON`;
    - SQLite: `EXPLAIN QUERY PLAN`.
  - On a full scan of a table above a row threshold, suggest the line to add, with the call site, e.g. `__indexes__ = [Index("author_id", "created_at")]` on `Post`. Never change anything automatically.

### 8.3 Read-your-writes across requests (replicas) — M

- **Status:** GitLab built this in its own Rails application (database load balancing with WAL positions). No ORM offers it.
- **Why:** sticky reads only cover one request (one task). After "save, then redirect", the next request may read from a replica that has not replayed the write yet, so the data looks lost.
- **How:**
  - After a commit on the primary, read its position: PostgreSQL `pg_current_wal_lsn()`, MySQL `@@gtid_executed`.
  - Hand it to the client as a consistency token. The web middleware sets a cookie or header with a short TTL; `engine.consistency_token()` serves other flows, such as passing it to a background job.
  - On the next request, use a replica only if it has replayed that position, otherwise read from the primary. Cache each replica's position for a short time.
    - PostgreSQL: `pg_last_wal_replay_lsn() >= token`.
    - MySQL: `GTID_SUBSET(token, @@gtid_executed)`.

### 8.4 Automatic query pipelining — L

- **Status:** exists in drivers (node-postgres with `pipeline: true`, Drogon's auto-batch in C++, tokio-postgres in Rust). No Python ORM does it automatically.
- **Why:** different queries started at the same time (`asyncio.gather`, GraphQL resolvers) would share one network round trip, not only same-shaped relation loads.
- **How:**
  - asyncpg has no public pipeline API, so this needs a psycopg 3 engine (`postgresql+psycopg://`) using `AsyncConnection.pipeline()`.
  - Queue the queries started in the same event-loop tick on one connection, send them with one sync, and match the results in order.
  - A failing query aborts the rest of the pipeline until the sync, so each query needs its own error handling.
  - Measure first: the gain is on networked databases with concurrent queries.

### 8.5 Single-flight reads — S to M

- **Status:** one small Rust library has it (bsql-core, opt-in); no major ORM. The pattern is Go's `singleflight`.
- **Why:** when 100 requests run the same query at the same moment (a busy page), send it once.
- **How:**
  - Opt-in with `create_engine(..., single_flight=True)`; reads only (the same check as replica routing).
  - The key is the engine, SQL text and parameters. Queries inside transactions are excluded, because each transaction has its own snapshot.
  - Share the driver rows; each caller hydrates its own instances, so identity maps stay separate.
  - Close to `DeferredAutoBatcher`.

### 8.6 Prefetch learned per call site — M to L

- **Status:** no major ORM. Closest: elif-orm (a small Rust crate) tracks access per relation, not per call site, and a patent describes choosing eager or lazy fetching per retrieval point.
- **Why:** sibling loading already brings N+1 down to two queries, but the second one only starts when the relation is first accessed. Starting it right after the main query hides that wait.
- **How:**
  - Key: the call site (file and line of the first frame outside `lunarphase`) plus the model.
  - Record which relations are accessed on its results; sibling loading already sees every such access.
  - After enough observations with a high hit rate, start `eager_load()` for those relations as a task right after the main query.
  - Off by default. Keep an LRU of call sites with a bounded size, and forget relations that stop being used. Report hits and misses (8.7), since a wrong guess wastes a query.

### 8.7 "Queries avoided" report — S

- **Status:** debug toolbars show the queries that ran, not the ones that were avoided. None found.
- **Why:** it makes the value of sibling loading and batching visible: good for debugging, demos and the README.
- **How:**
  - Count per task (contextvar):
    - sibling loads (N instances served by one query is N − 1 queries saved);
    - batcher coalescing;
    - identity-map hits;
    - batched UPDATE rows.
  - The development middleware logs one line per request, e.g. `GET /posts: 5 queries, 47 avoided`, and adds it to the `Server-Timing` header from section 4.

### Already exist elsewhere (not planned)

- **Race-condition explorer** forcing interleavings of concurrent transactions: `frontrun` and `isolab` (2026).
- **Migration round-trip verification** (upgrade, downgrade, upgrade, compare schemas): Seqwall, Flyway's shadow database, and migration-checker for PHP.

### References

- [Django ticket #13312](https://code.djangoproject.com/ticket/13312) (NULL ordering across databases), [SQLite: NULL handling](https://sqlite.org/nulls.html)
- [GitLab: database load balancing](https://docs.gitlab.com/development/database/load_balancing), [PostgreSQL read-your-write with WAL positions](https://dzone.com/articles/postgresql-read-your-write-wal-replica-routing)
- [psycopg 3: pipeline mode](https://psycopg.org/psycopg3/docs/advanced/pipeline.html), [libpq pipeline mode](https://www.postgresql.org/docs/18/libpq-pipeline-mode.html), [Drogon auto-batch](https://www.github.com/drogonframework/drogon-docs/blob/master/ENG-08-5-Database-auto_batch.md), [pipelining in node-postgres](https://blog.platformatic.dev/query-pipelining-in-node-postgres-2-3x-throughput-with-one-line-of-code)
- [bsql-core singleflight](https://docs.rs/bsql-core/latest/bsql_core/singleflight/index.html)
- [elif-orm eager loader](https://docs.rs/crate/elif-orm/0.7.1/source/src/loading/eager_loader.rs)
- [frontrun](https://lucaswiman.github.io/frontrun/orm_race.html), [isolab](https://pypi.org/project/isolab), [Seqwall](https://awesome.ecosyste.ms/projects/github.com%2Frealkarych%2Fseqwall), [Flyway: verifying migration scripts](https://www.red-gate.com/hub/university/learning-pathways/database-devops-learning-pathway/database-test-quality-processes/basic-migration-checks/verifying-v-u-migration-scripts/)

---

## 9. Query cache (opt-in) — M per stage

Keep the results of chosen queries in memory (or Redis) for a while, so repeated reads skip the database.

### 9.1 Decision: off by default

- **Principle:** optimisations that cannot change a query's result are on by default (sibling loading, batched UPDATEs, sticky reads). Those that can change it are opt-in (`ilike()`, `nulls=`, portable mode). A cache can return data that has changed in the database, so it is opt-in.
- **Why not on by default:**
  - writes from outside the ORM would be served stale until the TTL;
  - workers caching in their own memory would disagree;
  - applications upgrading would silently get cached results;
  - tests would leak results into each other;
  - "why doesn't the data change?" bugs are hard to find;
  - memory would grow with every query.
- **Precedent:** Hibernate's second-level cache is off by default, and Laravel and Rails cache only what the code asks for. django-cachalot caches everything automatically; convenient, but stale data can appear where the developer did not expect it.
- **Division of work:** the developer chooses *what* to cache and *for how long*. The ORM decides *when* a cached result is stale. No manual `forget()`, which is the classic bug of hand-written caching.

### 9.2 Measurements (prototype, 2026-12-02, Apple M1)

| Case | Query | Cache hit | Faster |
|---|---|---|---|
| SQLite in memory, lookup by id | 43.8 µs | 7.3 µs | 6× |
| SQLite, 1000 rows | 1.38 ms | 0.51 ms | 2.7× |
| PostgreSQL (Docker, localhost), lookup by id | 820 µs | 12.1 µs | 68× |
| PostgreSQL, 1000 rows | 2.07 ms | 0.51 ms | 4× |

- A hit still builds new instances (about 0.5 µs per row), so long lists gain less than single-row lookups.
- The prototype's PostgreSQL lookup crossed Docker's VM network (about 0.8 ms per round trip), similar to a database on the same network in production (typically 0.3–1 ms).
- **The gain depends on the hit rate.** With the PostgreSQL numbers above:
  - 90% hits average about 93 µs instead of 820 µs (about 9× faster);
  - 20% hits average about 660 µs, which is barely worth the memory and complexity.
- **Costs:**
  - none when unused;
  - a copy of the rows on a miss;
  - next to nothing per write with an in-memory cache;
  - **one Redis round trip per commit with the Redis backend**, since the table versions are shared there.

### 9.3 API

```python
engine = create_engine(url, cache=MemoryCache(max_entries=10_000))      # storage only: nothing is cached yet
engine = create_engine(url, cache=RedisCache("redis://localhost:6379"))  # shared by workers (redis extra)

product = await Product.where(id=7).cache(ttl=60).first()                # per query
popular = await Product.query().cache(ttl=60, stale_while_revalidate=30).all()

class Country(Model):
    __cache__ = 3600                                                     # every query of this model

await Country.query().no_cache().all()                                   # bypass for one query
await engine.cache.invalidate(Product)                                   # after changes made outside the ORM
```

- Without a cache backend, `.cache()` does nothing (debug log only), so the same code runs in tests and CLIs without Redis.
- Queries inside a transaction neither read nor fill the cache. They must see their own uncommitted writes, and uncommitted data must never be cached.

**Choosing a backend** (for the docs):

| | `MemoryCache` (RAM) | `RedisCache` |
|---|---|---|
| Where | In each worker process | A separate Redis (or Valkey) server, shared |
| Hit | About 7–12 µs (prototype, 9.2) | Plus one Redis round trip, typically 0.1–1 ms depending on the network (not measured yet) |
| Several workers | One copy and one miss per worker | One miss fills the entry for every worker |
| Invalidation across workers | Broadcast, applied a few milliseconds later (9.5) | Versions live in Redis and apply at once; one round trip per commit |
| After a restart or deploy | Empty | Kept |
| Memory | Multiplied by the number of workers | Central, limited by Redis `maxmemory` |
| Needs | Nothing | A Redis server and the `redis` extra |

- **RAM** suits one process, small applications and reference data (countries, categories, settings). It is the fastest, with no network at all.
- **Redis** suits many workers or servers (`gunicorn -w 8`, several Kubernetes pods), and keeps entries across deploys. The gain is smaller: a PostgreSQL lookup of 820 µs against roughly 300 µs from Redis is about 2–3× faster, not 68×. It pays off most for heavy queries (joins, aggregates) that take milliseconds in the database.
- **Both, in two tiers:** stage 4 in 9.7.

### 9.4 What is cached

- **Key:** a hash of dialect + compiled SQL + parameters. The compiled SQL already contains the soft-delete scope, `with_trashed()`, `limit()` and so on, so every variant gets its own entry. The compiled query cache (7.7) makes the key nearly free.
- **Value:** the driver rows as immutable tuples, plus the version of every table the query read (main table, joins, subqueries, relations loaded with it). Never model instances: they are mutable and would leak changes between requests. Each hit hydrates new instances, so dirty tracking, the identity map and sibling loading behave as usual.
- **Limits:** a maximum number of entries or bytes (LRU), plus the TTL.
- **Format in Redis:** the in-memory cache keeps the tuples as they are; Redis needs them serialised.
  - **Never `pickle`:** anyone who can write to Redis could then run code in every worker that loads an entry.
  - **Use a safe format:** msgpack or JSON, with type tags for the values JSON lacks (`datetime`, `date`, `Decimal`, `bytes`). Decoding must give back exactly what the driver returned, so a hit hydrates the same instances as a miss. Test this per dialect and field type.
  - **Encrypted columns (10.3)** stay ciphertext in the entry; they are not decrypted before caching.

### 9.5 Automatic invalidation: table versions

- **Mechanism:** every table has a version number. A write through the ORM increments it, and an entry is valid only while the versions it recorded equal the current ones. Entries are never searched or deleted one by one; stale ones age out through LRU and TTL. The check compares a few integers.
- **Two rules that make it correct:**
  1. **Increment after COMMIT, never at write time.** Collect the touched tables on the `_Transaction`, increment them only when the commit succeeds, and drop them on rollback. If a version were bumped before the commit, another request could still read the old rows and cache them under the new version, which would stay stale until the TTL. This shares its foundation with `after_commit` (1.1).
  2. **Record the versions before running the query, not after.** Otherwise a commit landing between the query and the recording would tag old rows with the new version.

  With both rules, no ordering of concurrent requests can store old data under a current version.
- **Writes that increment versions:**
  - `save()`, `create()`, `delete()`, `restore()`, `force_delete()`;
  - `bulk_create()`, `bulk_update()`, `query.update()`, `query.delete()`, upsert;
  - pivot writes (`attach()`, `detach()`, `sync()`) increment the pivot table, which relation queries read;
  - a unit-of-work commit, for every table it wrote;
  - migrations;
  - **foreign keys with `ON DELETE CASCADE` / `SET NULL`:** the database changes the child rows without the ORM, so deleting a parent also increments the child tables, known from the models' `ForeignKeyField`s.
- **Per table, not per row:** a cached `WHERE price < 100000` can gain a row when another product's price drops. Finding the affected queries would mean evaluating every cached condition, so the whole table counts as changed: coarse, but always correct. Frequently written tables therefore have low hit rates.
- **Exception:** lookups by primary key (`find(pk)`, 2.2) depend on one row only, so they can be invalidated per row (key `products:7`). These are the most common cached reads.
- **Several workers:**
  - With Redis, the versions live there (`INCR`, one round trip per commit for all its tables).
  - With the in-memory cache, a commit broadcasts the incremented tables (Redis pub/sub or PostgreSQL `LISTEN` / `NOTIFY`, see 7.14). Other workers apply it a few milliseconds later; document that window.
- **Not seen by the ORM, so the TTL is the worst-case bound:**
  - raw SQL through `engine.execute()` (simple `INSERT INTO t` / `UPDATE t` / `DELETE FROM t` can be recognised; otherwise `engine.cache.invalidate("t")`);
  - other services writing to the same database;
  - database triggers.

### 9.6 Helping developers choose

Extend the "queries avoided" report (8.7) with hit rates per call site, so the developer decides from numbers:

```text
app/products.py:42  Product.where(id=?).cache(ttl=60)  hit rate 94%  → 1,240 queries avoided
app/orders.py:18    Order.where(...).cache(ttl=30)      hit rate 3%   → orders is written 120×/min; the cache does not help
```

**Good fits:** reference data (countries, categories, settings) and busy read-mostly pages.
**Bad fits:** frequently written tables (orders, logs, sessions), and data that must always be exact (balances, stock, payment status).

### 9.7 Stages

1. In-memory cache with `.cache(ttl=...)` and `__cache__`, table versions incremented after commit, TTL, LRU, and bypass inside transactions.
2. Redis backend shared by workers (`redis` extra), or broadcast invalidation for the in-memory cache.
3. Stampede protection with single-flight (8.5): when a popular entry expires, one request refreshes it. Plus `stale_while_revalidate`, which serves the old value while an asyncio task refreshes it.
4. Two tiers: `TieredCache(MemoryCache(...), RedisCache(...))`, RAM in front of Redis.
   - **Reads:**
     - a hit in RAM costs microseconds;
     - a miss in RAM reads Redis and copies the entry into RAM;
     - a miss in both runs the query.
   - **Version checks:** checking the table versions in Redis on every RAM hit would cost a round trip and lose the gain. Instead:
     - each worker keeps the versions in memory;
     - a commit increments them in Redis and broadcasts them over Redis pub/sub;
     - RAM hits are checked against the local versions, as in the RAM-only mode.
   - **Reconnecting:** while the pub/sub connection is down, a worker cannot know about other workers' commits. So it stops serving from RAM, and when it reconnects it reloads the versions from Redis.

---

## 10. Encryption

Researched on 2026-12-02. It replaces the plan in 7.8. Each subsection gives its effort; the stages are in 10.10.

### 10.1 Principle: encrypt at the ORM boundary

- **What it means:** values are encrypted in `to_db()` and decrypted when they are read back (10.9).
- **What sees only ciphertext:** everything between the ORM and the database:
  - the SQL log;
  - the query cache (9.4 stores driver rows);
  - replicas, backups and dumps;
  - WAL and binlog archives.
- **Why it matters:** those copies cannot be edited, but they can be made unreadable. Crypto-shredding (10.5) depends on this.
- **Not covered:**
  - plaintext the application copies elsewhere: its own logs, e-mails, search indexes, analytics exports, third parties;
  - raw SQL through `engine.execute()`.

### 10.2 Sensitive fields: `sensitive=True` — S

- **Why:** this closes a leak that exists today. `_log_sql()` in `lunarphase/db/engine.py` logs every parameter with `repr()` when `echo=True` or the `lunarphase.sql` logger is at DEBUG. National ID numbers, e-mail addresses and tokens end up in log files.
- **Reference:** Rails `filter_attributes`, so this is not unique. It is small and worth doing first.
- **How:**
  - A field option `sensitive=True`, usable with or without `encrypted=True`.
  - The compiler knows which column each parameter belongs to. It passes the parameters as a tuple subclass that records the sensitive positions; `_log_sql()` writes `'<redacted>'` there. The driver still receives the real values, and the engine's method signatures stay the same.
  - Pydantic `"read"` schemas leave sensitive fields out unless they are named in `include=`, as with the soft-delete column. Alternatively, they type them as `SecretStr`.
  - `repr()` of an instance already shows only the primary key; keep it that way.

### 10.3 Encrypted columns with envelope encryption — M

- **Kept from 7.8:**
  - `encrypted=True` uses AES-256-GCM through `cryptography`, installed with a new `encryption` extra.
  - Each value gets a random nonce, so equal values encrypt differently.
- **Envelope encryption, three layers:**

  ```text
  key provider (KMS / Vault / environment variable)
  └── KEK, one master key           never written to the database
      └── DEK, one per key owner    in the key table, wrapped by the KEK
          └── encrypted columns     users.email, orders.shipping_address, ...
  ```

  - **How the keys are used:**
    - the KEK is unwrapped once, at startup;
    - DEKs are unwrapped locally with AES key wrap (about 2 µs each) and kept in a cache.
  - **Why not one KMS key per user:** AWS KMS charges US$1 per key per month, and every use of a KMS key is a network call.
  - **Without per-owner keys** (no `__encryption_key__`, 10.5), each model uses one DEK.
- **Key providers:** pluggable, through `create_engine(..., encryption=KeyProvider(...))`. Providers:
  - an environment variable (for development);
  - AWS KMS;
  - Google Cloud KMS;
  - HashiCorp Vault.
- **Value format:** `version | key id | nonce (12 B) | ciphertext | tag (16 B)`. Each value carries its key id, so decryption never needs to know who owns the row.
- **Storage:** a binary column (`BLOB` / `BYTEA` / `VARBINARY`, with `BinaryField` from 7.1), not base64 text, which would add a third.
  - Size: a 33-byte address becomes 61 bytes plus the version and key id.
- **Binding values to their place (AAD):**
  - **The attack:** someone with database access copies another person's encrypted bank account number into their own row; it still decrypts.
  - **The defence:** pass table, column and key owner as associated data, so a value copied to another column or another owner's row fails to decrypt.
  - **The limit:** binding to the row itself needs a key known before `INSERT` (UUIDs, 7.1).

### 10.4 Blind indexes and an encryption-aware compiler — M

- **Status:**
  - Blind indexes exist for Ruby (the `blind_index` gem) and PHP (CipherSweet, with Laravel and Doctrine adapters). CipherSweet lists its Python version as "coming soon".
  - No Python ORM was found with blind indexes.
  - The query rewriting, build-time errors and hidden collision filtering below were not found anywhere.
- **Why:** randomised ciphertext cannot be searched. Deterministic encryption can be searched, but it shows which rows share a value, so blind indexes replace the AES-SIV option of 7.8.
- **How:**
  - **Declaring:** `StringField(encrypted=True, blind_index=True)` adds a column `<name>_bidx` holding an HMAC of the normalised value. The HMAC key is separate from the encryption keys and comes from the same provider.
  - **Rewriting queries:** the compiler turns `Person.where(Person.nik == "3201...")` into `WHERE nik_bidx = ?`, with the HMAC as the parameter. `in_()` works the same way.
  - **Transformed indexes:** `blind_indexes={"last4": lambda v: v[-4:]}`, queried with `Person.phone.blind("last4") == "1234"`.
  - **Truncated indexes:**
    - **What they do:** keeping e.g. 16 bits of the HMAC makes many values share an index, which makes frequency analysis harder.
    - **Hidden collisions:** the ORM decrypts the candidate rows and drops those that do not match exactly, so callers never see collisions.
    - **Correctness rules:** `first()`, `limit()` and `count()` must not trust SQL's `LIMIT` and `COUNT` on such a filter; they fetch candidates until enough exact matches are found.
    - **Cost:** more rows per lookup.
  - **Rejected queries:** ordering, ranges, `like()` and `ilike()` on an encrypted column raise an explanatory error when the query is built, instead of returning wrong results.
  - **Migrations:** `make:migration` creates the index columns and a database index on each.

### 10.5 Crypto-shredding: erase data by deleting its key — L

- **Status:** a known technique (MongoDB describes it for client-side field-level encryption). No ORM was found that builds it in.
- **Why:** people have a right to have their data erased (GDPR article 17; in Indonesia, UU PDP, Law 27/2022). `DELETE` reaches only the live database. Copies remain in:
  - backups, which are often immutable on purpose, against ransomware;
  - WAL and binlog archives;
  - dead rows before `VACUUM` (PostgreSQL) and free pages (SQLite);
  - dumps and logs.

  Editing backups for every request is not practical.
- **Idea:** every owner (a user or a tenant) has their own DEK. Delete the DEK, and every copy of that owner's encrypted values becomes unreadable at once, wherever it is.
- **Declaring the owner:**

  ```python
  class User(Model):
      __encryption_key__ = "id"             # the row owns its key
      email = StringField(encrypted=True, blind_index=True)
      name = StringField(encrypted=True)
      country = StringField()               # not sensitive, not encrypted

  class Order(Model):
      __encryption_key__ = "user_id"        # encrypted with the customer's key
      user_id = ForeignKeyField(User)
      shipping_address = StringField(encrypted=True)
      total = FloatField()
  ```

  - **Auto-increment ids:** the id does not exist before `INSERT`. The ORM creates the key with a random key id first and fills in its owner after the `INSERT`, in the same transaction. UUID keys (7.1) avoid this.
- **Writing:**
  - The ORM looks up the owner's DEK in the in-memory key cache, then in the key table.
  - A missing DEK is created with an insert that ignores duplicates, followed by a read. This way, two concurrent requests cannot create two keys.
- **Reading:** collect the distinct key ids of a result, and load the uncached ones with one `WHERE key_id IN (...)` query. This is the sibling-loading idea applied to keys: 1000 orders of 300 users need one key query, not 300.
- **`await engine.keys.shred(User, 42)`:**
  1. Delete the wrapped key, but keep a tombstone (`key_id`, `shredded_at`). Then:
     - reads return a `Shredded` marker instead of a "missing key" error that looks like corruption;
     - writes for that owner raise instead of silently creating a new key.
  2. Drop the key from the local key cache.
     - Other workers cache keys with a short TTL (e.g. 60 s), so the erasure is complete everywhere within that time.
     - The query cache holds ciphertext and needs nothing.
  3. Record the key id and the time in a shred log; it holds no personal data.
  4. `DELETE` the live rows as usual. Shredding covers the places `DELETE` cannot reach; it does not replace it.
- **The main trap: the keys are backed up too.**
  - **The problem:**
    - if the key table lives in the same database, last night's backup holds both the encrypted values and their DEK;
    - the KEK is still in use for everyone else;
    - so restoring that backup makes the data readable again.
  - **The fixes:**
    - **Separate key store:** keep the key table in its own database or in Vault, with a short backup retention (e.g. 7 days).
      - Main backups can still be kept for a year and stay immutable.
      - The erasure is complete when the last key backup that holds the key expires.
    - **Reapplying shreds after a restore:** `lunarphase keys:reapply-shreds` deletes again every key named in the shred log. Keep the shred log in a separate append-only store.
  - **What remains:** the key store must still be backed up, because losing it loses all encrypted data. This risk can only be managed, not removed.
- **What shredding does not erase:**
  - **Unencrypted columns** (`total`, `created_at`, `country`, `user_id`). Combined, such metadata can still identify a person, so delete or anonymise it in the live database.
  - **Blind indexes.**
    - Lookups such as login by e-mail need a global HMAC key, because the user is not known yet.
    - So whoever holds that key can test whether a value exists in an old backup.
    - Truncation (10.4) reduces this but does not remove it.
  - **Plaintext copies outside the ORM** (10.1).
  - **Data that belongs to two people,** e.g. a chat message from A to B.
    - Encrypted with A's key, erasing A also erases B's copy.
    - The developer chooses a key per conversation or per sender; `__encryption_key__` makes that choice explicit.
- **Legal status:** data that cannot be decrypted is generally considered beyond use. Whether that meets a particular regulator's erasure duty must be confirmed by legal counsel. Document this, and do not claim compliance.

### 10.6 Per-tenant keys (bring your own key) — M

- **When:** after 10.5 and the scopes of 3.4.
- **Why:** enterprise customers of a SaaS product want their data under a key in their own KMS. Revoking it locks everyone out, including the SaaS operator.
- **How:**
  - Use the mechanism of 10.5 with the tenant as the key owner.
  - The tenant's KMS key wraps the tenant's DEK, through a key provider per tenant.
  - Combine with global scopes (3.4) for tenant filtering.

### 10.7 Tamper-evident history — M (with 7.10)

- **Status:**
  - SQL Server 2022 and Azure SQL have ledger tables, for SQL Server only.
  - .NET has EfCore.TamperEvident.
  - Nothing was found for Python, nor anything that works across PostgreSQL, MySQL and SQLite.
- **How:**
  - **The chain:** each row of the history table (7.10) stores `SHA-256(previous hash + row content)`. The row content is serialised canonically: sorted keys, and normalised types for datetimes, decimals and NULL.
  - **Verifying:** `lunarphase audit:verify` recomputes the chain. Changing, inserting or deleting one row breaks every later hash.
  - **Protection from the database administrator:** a periodic digest (the latest hash and row count) is exported outside the database, to a file or write-once storage. Even a database administrator then cannot rewrite history unnoticed.
  - **Concurrent writers:** they must take turns at the head of the chain (`SELECT ... FOR UPDATE` on a state row, 7.3), or the chain forks.

### 10.8 Encryption migrations and key rotation — M

- **Encrypting an existing column:**
  - `make:migration` detects a field that gained `encrypted=True`.
  - The column type changes from text to binary, so the migration adds `<name>_enc`.
  - It fills `<name>_enc` in chunks (`chunk()`, 2.3), then drops the old column and renames the new one.
  - Until then, the ORM reads `<name>_enc` when it is set and the plaintext column otherwise.
- **Key rotation:**
  - `lunarphase keys:rotate --kek` wraps every DEK again with the new KEK. It is fast, because the data is not touched.
  - `lunarphase keys:rotate --dek` encrypts the values again with new DEKs: in the background, in chunks, resumable. The key id in each value says which key it needs.

### 10.9 Measurements (2026-12-02, Apple M1, `cryptography` 50.0.2)

| Operation | Time |
|---|---|
| Encrypt one value (including a random nonce) | 2.34 µs |
| Decrypt one value | 0.85 µs |
| Unwrap one DEK locally (AES key wrap), once per owner, then cached | 1.95 µs |
| Decrypt 1000 rows × 2 encrypted columns, 300 owners | 1.74 ms |

- **One-row lookups:** they gain about 2 µs, which is nothing next to the query itself (44 µs on SQLite, 820 µs on PostgreSQL; 9.2).
- **Long lists:** decrypting everything about doubles the cost of loading 1000 rows on SQLite (1.38 ms). Two ways to reduce it:
  - **decrypt lazily,** on first attribute access, so columns a page does not use are never decrypted;
  - **decrypt a whole result in one Rust call,** without Python overhead per value. This is not measured yet; see section 6.

### 10.10 Stages

1. `sensitive=True` (10.2).
2. Encrypted columns with envelope encryption, key providers, AAD and lazy decryption (10.3), plus blind indexes and the compiler rewrite (10.4).
3. Crypto-shredding (10.5), encryption migrations and key rotation (10.8).
4. Tamper-evident history together with 7.10 (10.7), and per-tenant keys (10.6).

### References

- [CipherSweet](https://ciphersweet.paragonie.com/), [blind index internals](https://ciphersweet.paragonie.com/internals/blind-index), [eloquent-ciphersweet](https://packagist.org/packages/paragonie/eloquent-ciphersweet), [Ruby gem blind_index](https://github.com/ankane/blind_index)
- [Crypto-shredding (Wikipedia)](https://wikipedia.com/wiki/Crypto-shredding), [MongoDB CSFLE: right to erasure](https://www.mongodb.com/es/docs/upcoming/core/csfle/tutorials/right-to-erasure/), [crypto-shredding for GDPR on Google Cloud](https://oneuptime.com/blog/post/2026-02-17-how-to-set-up-crypto-shredding-for-gdpr-right-to-erasure-compliance-in-google-cloud/view)
- [AWS KMS pricing](https://aws.amazon.com/kms/pricing/)
- [SQL Server / Azure SQL ledger](https://learn.microsoft.com/en-us/azure/azure-sql/database/ledger-overview), [EfCore.TamperEvident](https://dev.to/furkiak/building-a-zero-trust-tamper-evident-audit-trail-in-ef-core-and-why-standard-logs-fail-20om)

---

## 11. Gaps found later

Found on 2026-12-02 by checking the code and the repository after the sections above were written. None of these are mentioned elsewhere in this plan.

### 11.1 Time zones in `DateTimeField` — S to M (a correctness bug)

- **Found by a test on SQLite:**

  ```text
  stored:  A 09:00+07:00 (= 02:00 UTC),  B 03:00+00:00,  C 04:00 without a zone
  order_by("at")              → B, C, A     A should come first
  where(Ev.at > 05:00 UTC)    → [A]         A should not match
  sorted() of loaded values   → TypeError: can't compare offset-naive and offset-aware datetimes
  ```

- **Causes:**
  - SQLite stores the `isoformat()` text including the offset, so values compare as strings.
  - PostgreSQL gets `TIMESTAMP` (without time zone), and MySQL's `DATETIME` has no zone either. What their drivers do with aware values is not tested yet.
  - One column can hold both naive and aware values.
- **Why it matters:** Indonesia alone has three zones (WIB, WITA, WIT), and servers often run in UTC.
- **How (together with 7.1):**
  - `DateTimeField(timezone=True)` converts aware values to UTC on write and returns aware UTC values. Storage per database:
    - PostgreSQL: `TIMESTAMPTZ`;
    - MySQL: `DATETIME` in UTC;
    - SQLite: normalised UTC text.
  - Without `timezone=True`, aware values must not be stored as they are. Either reject them with a clear error, or convert them to UTC and drop the zone; decide which. Either way, a column never mixes the two kinds.
  - The chosen behaviour is a breaking change, so it belongs before 1.0.
  - `_utc_now()` (timestamps, soft deletes) follows the field's setting.
  - Add aware datetimes to the dialect consistency tests and the fuzz tests, on all three databases.

### 11.2 Transaction controls — S to M

- **Isolation level:** `engine.transaction(isolation="serializable")` (also `"repeatable_read"` and `"read_committed"`). None can be set today.
  - SQLite transactions are always serializable; accept that and document it.
  - A savepoint cannot change the level; raise.
- **Retries:**
  - **When:** a serialization failure (PostgreSQL `40001`) or a deadlock (MySQL `1213`, PostgreSQL `40P01`) needs the whole transaction to run again, with a short random backoff.
  - **API:** an `async with` block cannot run twice, so retries need a function: `await engine.run_transaction(fn, retries=3)` or a `@transactional(retries=3)` decorator.
  - **Rules:** only the outermost transaction retries. `after_commit` callbacks (1.1) run once, after the attempt that commits.
- **Timeouts:** `query.timeout(2.0)` and `create_engine(..., statement_timeout=...)`, so one slow query cannot hold a pooled connection indefinitely.
  - PostgreSQL: asyncpg's per-call `timeout`, or `SET LOCAL statement_timeout`.
  - MySQL: the `MAX_EXECUTION_TIME` hint, for `SELECT` only.
  - SQLite: interrupt from a progress handler.
  - A timeout on the client side alone does not stop the server, so the connection must then be discarded.
- **Health check:** `await engine.ping()` runs `SELECT 1` on the primary, and optionally on each replica, for readiness probes. The web integrations could expose it.

### 11.3 Databases, drivers and poolers — S to M

- **MariaDB:** many Indonesian hosts (cPanel, shared hosting) run MariaDB rather than MySQL, and it has never been tested.
  - **Known differences:**
    - `JSON` is an alias of `LONGTEXT`; check JSON paths and the `NULLIF` handling;
    - `INSERT ... RETURNING` exists since 10.5;
    - version strings differ for introspection.
  - **CI:** add a MariaDB 11 LTS service to the live database job, and run the whole suite including the fuzz tests.
- **PgBouncer and cloud poolers (Supabase, Neon):**
  - **The problem:** asyncpg's prepared statement cache conflicts with transaction pooling.
  - **Fixes that exist today:** `connect_args={"statement_cache_size": 0}` works, and PgBouncer 1.21+ can track prepared statements (`max_prepared_statements`).
  - **To do:** document both, and test against PgBouncer in CI.
- **More drivers:**
  - psycopg 3: async, and its pipeline mode is the basis for 8.4;
  - asyncmy: aiomysql changes slowly.

  The URL selects the driver (`postgresql+psycopg://`), and the whole suite runs for each driver.

### 11.4 Relations Laravel developers expect — M

- **Polymorphic relations:**
  - **Declaring:** `MorphTo("commentable")` stores `commentable_type` and `commentable_id`, and each parent declares `MorphMany(Comment, name="commentable")`.
  - **Eager loading:** groups the rows by type, with one query per type.
  - **Type map:** `__morph_name__ = "post"` keeps Python class names out of the data, so renaming a class does not break stored rows.
  - **Limit:** no foreign key constraint is possible; document it.
- **Through relations:** `HasManyThrough(Post, through=User)` (country → users → posts) and `HasOneThrough`, as one JOIN, with eager loading and sibling loading like `BelongsToMany`.
- **`to_dict()`:** honours `__hidden__` / `__visible__`, nests loaded relations and writes datetimes as ISO text, like Laravel's `toArray()` and `$hidden`. Sensitive fields (10.2) are hidden by default.

### 11.5 Project health — S each

None of these exist in the repository today.

- **`SECURITY.md`** and GitHub's private vulnerability reporting: where to report, which versions get fixes, and the expected response time.
- **Dependency audits:** Dependabot for pip, Cargo and GitHub Actions, plus `cargo audit` and `pip-audit` jobs in CI. The pyo3 advisory (RUSTSEC-2025-0020) was found by hand.
- **Automatic coverage:**
  - **Today:** the README badge (88%) is written by hand. Measured on 2026-12-02 (SQLite only, Rust and fallback runs combined):
    - 88% at `v0.2.0` (1,506 statements, 66 tests);
    - 88% on `feat/phase9-v1.0` (4,639 statements, 277 tests).
  - **Guard:** `--cov-fail-under=88`, so coverage cannot drop unnoticed. Generate the badge in CI.
  - **Live databases:** collect coverage in the live MySQL / PostgreSQL job too, and combine it with the SQLite runs. The lowest files are mostly dialect code that only that job runs: `db/engine.py` 72%, `migrations/columns.py` 64%, `migrations/schema.py` 76%.
- **`CONTRIBUTING.md`**, issue and pull request templates, and a code of conduct: needed before other maintainers can join.
- **Support policy:**
  - which Python, PostgreSQL, MySQL, MariaDB and SQLite versions are supported, and for how long;
  - how deprecations work: warn for one minor release, remove in the next; 1.0 adds semver guarantees;
  - Python 3.9 reached end of life in October 2025; decide whether to drop it in 0.3.0.
- **Documentation:**
  - an API reference generated from docstrings (mkdocstrings);
  - docs per version (`mike`), since 0.x releases contain breaking changes;
  - guides for developers coming from Eloquent, Django and SQLAlchemy;
  - one complete example application (FastAPI, auth, relations, migrations, seeders, tests), beyond `examples/fastapi_app.py`.

---

## Suggested order

1. **11.5** security policy, dependency audits, automatic coverage: about half a day, and they make the project trustworthy before 0.3.0 is announced.
2. **11.1** time zones with **7.1** missing field types: 11.1 is a bug that returns wrong rows today; 7.1 is the most visible gap, since applications that store money cannot use floats.
3. **1.1** `after_commit`, **2.1** batched INSERT/DELETE, **1.3** optimistic locking: small, and they make writes more reliable.
4. **7.2** timestamps, **7.3** row locking, **10.2** `sensitive=True`: small and used every day; the last one stops personal data reaching the SQL log.
5. **11.3** MariaDB in CI and the PgBouncer documentation: the setups Indonesian users are most likely to run.
6. **1.2** upsert, **2.3** streaming and `cursor_paginate()`: the features most often missing in production.
7. **11.2** isolation levels, retries, timeouts and `ping()`: production controls that belong in 1.0.
8. **9** query cache, stages 1 and 2: builds on 1.1's after-commit foundation; large gains for read-mostly data on networked databases.
9. **8.1** portability checker, **8.7** "queries avoided" report: unique to LunarPhaseORM, and built on what already exists (the fuzz tests' semantic model, sibling loading).
10. **10** encryption, stages 2 and 3: blind indexes and crypto-shredding are not built into any Python ORM found, and erasure requests (GDPR, UU PDP) need them. Needs 7.1 (`BinaryField`, UUIDs) and 2.3 (`chunk()`).
11. **7.4** relation aggregates, **7.5** inverse relations, **11.4** polymorphic and through relations: relation queries on a par with Laravel.
12. **3.1** typed fields, **3.2** pytest plugin: the biggest developer-experience gains.
13. **6** the decision about Rust, before 1.0.
14. The rest as time allows. The strongest long-term differentiators are **7.6** (one-query relations), **7.14** (change feed), **8.3** (read-your-writes across requests), **8.4** (automatic pipelining) and **10.7** (tamper-evident history).
