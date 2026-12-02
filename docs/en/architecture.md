# Core Architecture

This page describes how LunarPhaseORM stores model state, turns database rows into objects, talks to the database drivers, and where the native Rust extension fits in. Performance figures come from [BENCHMARK.md](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/BENCHMARK.md).

---

## Layers

```
+---------------------------------------------------------------+
| Developer API: Model (Active Record), QueryBuilder, UnitOfWork |
+---------------------------------------------------------------+
| Instance state      | plain attributes + tuple snapshot       |
| Hydration           | generated per model and column layout   |
| Query compiler      | expression tree -> dialect SQL          |
| Relations           | sibling loading, eager loading, batcher |
+---------------------------------------------------------------+
| Engines: SQLite (aiosqlite), PostgreSQL (asyncpg), MySQL (aiomysql)
+---------------------------------------------------------------+
| Rust extension _lunarphase_rs (PyO3, abi3-py39):               |
|   SchemaDiffEngine (migrations)                                |
|   StateTracker / QueryCompiler / BatchAggregator (deprecated)  |
+---------------------------------------------------------------+
```

## Modules

| Module | Responsibility | Main classes and functions |
|---|---|---|
| `lunarphase.core.model` | Models, the Active Record API, hooks, soft deletes | `Model`, `ModelBase`, `SoftDeletes` |
| `lunarphase.core.fields` | Field descriptors (columns) and indexes | `StringField`, `IntegerField`, ..., `ForeignKeyField`, `Index` |
| `lunarphase.core.ast` | Expression trees for conditions, arithmetic and aggregates | `ColumnRef`, `BinaryOp`, `BooleanOp`, `Func`, `Count`, `Raw` |
| `lunarphase.core.relations` | Relations, sibling loading and eager loading | `HasMany`, `HasOne`, `BelongsTo`, `BelongsToMany` |
| `lunarphase.core.uow` | Unit of Work and identity map | `UnitOfWork`, `IdentityMap` |
| `lunarphase.query.builder` | Building queries and compiling them to each dialect's SQL | `QueryBuilder`, `CompoundQuery`, `CTE` |
| `lunarphase.query.batcher` | Coalescing concurrent relation loads | `DeferredAutoBatcher` |
| `lunarphase.db.engine` | Engines, connections, transactions, pools and replicas | `create_engine`, `DatabaseEngine`, `SQLiteEngine`, `PostgresEngine`, `MySQLEngine` |
| `lunarphase.migrations` | Schema introspection, diffing and the migration runner | `MigrationDiff`, `SchemaExtractor`, `MigrationRunner` |
| `lunarphase.seeding` | Factories and seeders | `Factory`, `Seeder` |
| `lunarphase.integrations` | Pydantic schemas and web framework integrations | `asgi`, `fastapi`, `litestar`, `sanic`, `pydantic` |
| `lunarphase.cli` | The `lunarphase` command | `cli_entrypoint` |
| `lunarphase.core.state` | Deprecated state trackers, removed in 1.0.0 | |

---

## Instance State and Dirty Tracking

Field values are ordinary instance attributes. `FieldDescriptor` is a *non-data* descriptor: it has `__get__` but no `__set__`, so Python resolves `user.age` from the instance `__dict__` without running any ORM code. The descriptor only runs on the class (`User.age` returns the field, used to build queries) or when a value was not loaded (it returns `None`).

Every instance also carries `_snapshot`, a tuple with the field values as they were last loaded or saved, aligned with the model's field order:

- Immutable values (`int`, `str`, `float`, `bool`, `None`, `bytes`, `datetime`) are stored by reference.
- Mutable values (JSON `dict`/`list`, custom objects) are deep-copied, so an in-place change such as `user.tags.append("x")` is detected.
- A field that was not loaded (e.g. excluded by `select()`) is marked as missing and is only reported as changed if you assign it.

`save()` compares the attributes with the snapshot. Most unchanged fields are still the very object stored in the snapshot, so they are skipped by an identity check. Only changed columns go into the `UPDATE`, and if nothing changed no SQL runs. Comparisons use Python `==`, so changing `26` to `"26"` counts as a change.

A hydrated instance uses about 233 bytes, against 911 bytes with the earlier Rust `StateTracker` design.

---

## Hydration

When a model class is created, the metaclass generates a hydrator function for it. This is the same technique `dataclasses` uses for `__init__`. The hydrator assigns the fields in a fixed order, calls `from_db` converters only for fields that define one (JSON, boolean, datetime), and builds the snapshot tuple. Because the assignment order is fixed, instances of a model share their `__dict__` key layout, which keeps them small.

Queries go through `DatabaseEngine.fetch_rows()`. It returns the column names and the driver's own rows, which are index-accessible: `sqlite3.Row`, `asyncpg.Record`, or tuples for MySQL. A second hydrator is generated for each column layout and reads those rows by position, so no dict is built per row. The same pass attaches the result's sibling group, which [sibling loading](relations-and-batching.md) uses. Inside `async with uow.begin()`, rows go through the identity map instead.

---

## Engines

| Engine | Driver | Notes |
|---|---|---|
| SQLite | `aiosqlite` | One shared connection plus a lock that keeps other tasks out of an open transaction. Each statement (execute, read, close) runs in a single worker-thread round trip. |
| PostgreSQL | `asyncpg` | Connection pool. `?` placeholders become `$1`, `$2`, ... (literals and comments are skipped). `JSONField` columns are `JSONB`. |
| MySQL | `aiomysql` | Connection pool. `?` becomes `%s` and a literal `%` becomes `%%`. |

`engine.transaction()` pins one connection for the duration of the block (via `contextvars`), so every statement in it runs atomically. A nested `transaction()` opens a savepoint on that connection. INSERT, UPDATE and DELETE statements are built in Python and cached per table, column set and dialect.

An engine created with `replicas=[...]` holds one engine per replica. Its `fetch_all()` / `fetch_rows()` send `SELECT` statements outside transactions to them in turn (unless the task has written, with `sticky=True`), and fall back to the next replica or the primary when one cannot be reached. See [Read Replicas](getting-started.md#read-replicas).

---

## The Rust Extension

`_lunarphase_rs` is built with PyO3 against the stable ABI (`abi3-py39`), so a single wheel works on CPython 3.9 and newer.

- **`SchemaDiffEngine`** compares model metadata with the live schema for `lunarphase make:migration`.
- **`StateTracker`**, **`QueryCompiler`** and **`BatchAggregator`** are **deprecated** and will be removed in 1.0.0. The ORM no longer uses them; creating one raises a `DeprecationWarning`, and so does using `lunarphase.core.state` (`PyStateTracker`, `create_state_tracker`, ...) or `RustQueryCompiler` / `HAS_RUST_COMPILER`.
  - Measurements showed that crossing the Python/Rust boundary on every attribute access, or for tiny string-building tasks, cost more than it saved. Details are in BENCHMARK.md.

Set `LUNARPHASE_DISABLE_RUST=1` to run without the extension. Everything except the Rust classes themselves has a pure-Python implementation, and the test suite runs in both modes.
