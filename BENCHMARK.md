# 📊 LunarPhaseORM Performance Benchmarks

End-to-end measurements of the operations applications actually perform: reading and writing model attributes, hydrating query results, saving rows, and loading relations. The numbers come from [`benchmarks/orm_benchmark.py`](benchmarks/orm_benchmark.py) and, for the comparison with other ORMs, [`benchmarks/compare_orms.py`](benchmarks/compare_orms.py). You can run both yourself.

---

## 🖥 Environment

- **Machine:** Apple M1, macOS (arm64)
- **Python:** CPython 3.14.4
- **Database:** SQLite 3.53 in-memory via `aiosqlite` 0.22 (isolates ORM overhead from network latency)
- **Rust extension:** `_lunarphase_rs` built with `maturin develop --release`

---

## 🔬 Method

- **Micro operations** (attribute access, hydration, query building): best of 5 runs of a tight loop, reported per operation.
- **Database operations:** median of 3,000 operations, so background load on the machine does not skew the result.
- **Memory:** growth in process RSS while holding 100,000 hydrated instances, measured in a fresh process before anything else runs.

Memory is deliberately **not** measured with `tracemalloc`, because it only sees allocations made by Python's allocator. Memory allocated by a native extension is invisible to it.

---

## 1. ⚡ Core ORM operations

"Before" is the v0.2.x architecture, where field values were stored in a per-instance `StateTracker` (Rust, or the Python fallback). "After" stores field values as plain instance attributes and keeps a compact tuple snapshot for dirty tracking. All three columns come from the same script on the same machine.

| Operation | Before: Rust tracker | Before: Python tracker | **After** | Speed-up vs Rust tracker |
|---|---:|---:|---:|---:|
| Read 3 attributes | 0.80 µs | 0.48 µs | **0.083 µs** | **9.6×** |
| Write 1 attribute | 0.29 µs | 0.16 µs | **0.048 µs** | **6.1×** |
| Hydrate 1 row | 2.09 µs | 1.67 µs | **0.86 µs** | **2.4×** |
| Build + compile a query | 18.9 µs | 19.3 µs | **19.2 µs** | — |
| `all()` 20,000 rows | 80.0 ms | 81.7 ms | **41.0 ms** | **2.0×** |
| `save()` (UPDATE) | 92.3 µs | 85.1 µs | **45.5 µs** | **2.0×** |
| `create()` (INSERT) | 81.4 µs | 86.9 µs | **47.5 µs** | **1.7×** |
| `where(id=...).first()` | 134.5 µs | 139.3 µs | **55.7 µs** | **2.4×** |
| Memory per hydrated instance | 911 bytes | 587 bytes | **233 bytes** | **3.9× smaller** |

### Where the gains come from

- **Plain attributes.** Every attribute read or write used to call into the state tracker, which in the Rust version meant crossing the Python/Rust boundary. Field values are now ordinary instance attributes, and the snapshot is compared only when you call `save()` or check `is_dirty`.
- **Generated hydrators.** Each model gets a generated row-to-instance function, the same technique `dataclasses` uses. Rows are read by index straight from the driver (`sqlite3.Row`, `asyncpg.Record`, MySQL tuples), without building an intermediate dict per row. The SQLite driver alone needs about 24 ms to fetch the 20,000 rows, so the ORM's remaining share of `all()` is under 1 µs per row.
- **One thread round trip per SQLite statement.** `aiosqlite` runs SQLite on a worker thread, and each round trip costs about 40 µs. A query used to make one round trip per cursor step (execute, fetch, close); it now runs all of them in a single call.

---

## 2. 🎯 N+1 queries in plain loops

Load 100 authors with 5 posts each, then loop over them:

```python
for author in await Author.all():
    await author.posts
```

| Strategy | SQL queries | Time |
|---|---:|---:|
| One query per author (`sibling_loading(False)`, the pre-0.3 behaviour) | 101 | 14.6 ms |
| **Sibling loading (default)** | **2** | **1.3 ms** |

The speed-up is about 11× on in-memory SQLite. Against a networked database the gap is larger, because each of the 99 avoided queries also pays network latency.

---

## 3. 🦀 About the Rust extension

Measured findings that changed the design:

- **`StateTracker`.** Per instance, it used more memory than the pure-Python tracker (911 vs 587 bytes), and reads and writes were slower, because each one crossed the FFI boundary. `Model` no longer uses it; it is deprecated and will be removed in 1.0.0.
- **`QueryCompiler`.** Building a single `INSERT` statement took about 0.89 µs in Rust versus 0.29 µs in Python. Converting the arguments across the FFI boundary costs more than the work itself. INSERT/UPDATE/DELETE statements are now built in Python and cached. Deprecated; removed in 1.0.0.
- **`BatchAggregator`.** Deduplicating 100,000 integer keys took 1.27 ms, against 1.16 ms for Python's built-in `set()`, which is also implemented in C. It is not used at runtime. Deprecated; removed in 1.0.0.
- **`SchemaDiffEngine`.** Still used for migration diffs. It is not on a hot path.

**Retracted figures.** Earlier versions of this document claimed 86% lower memory for `StateTracker` and a 38.8× speed-up for `BatchAggregator`. Both are withdrawn:
- The memory figures came from `tracemalloc`, which cannot see memory allocated by Rust.
- The `BatchAggregator` baseline was a Python `for` loop calling `set.add()`. That loop was timed under `tracemalloc`, and its timing also included building the key list. A fair baseline is a single `set(keys)` call.

---

## 4. ⚖️ Compared with other async ORMs

[`benchmarks/compare_orms.py`](benchmarks/compare_orms.py) runs the same workloads with LunarPhaseORM, SQLAlchemy and Tortoise ORM, plus the same statements written by hand on `aiosqlite` as the floor. Every ORM uses SQLite in memory through `aiosqlite`, so the table compares the work each ORM adds on top of the same driver. Each ORM runs in its own process; each of the 5 repeats starts from an empty database, and the table shows the median.

Measured on the machine above with CPython 3.13.11:

| Workload | aiosqlite (no ORM) 0.22.1 | LunarPhaseORM 0.2.0+ | SQLAlchemy 2.1.9 | Tortoise ORM 1.1.9 |
|---|---:|---:|---:|---:|
| Insert 1000 rows one by one, in one transaction | 28.6 ms | **35.1 ms** | 203.8 ms | 43.6 ms |
| Insert 1000 rows with one bulk call | 1.2 ms | **5.1 ms** | 9.3 ms | 6.4 ms |
| Load 1000 rows as objects | 0.7 ms | **1.3 ms** | 4.1 ms | 3.7 ms |
| Fetch 500 rows by primary key, one query each | 14.2 ms | **20.9 ms** | 102.6 ms | 44.6 ms |
| Change one field of 1000 loaded rows, save each one, in one transaction | 27.6 ms | **32.7 ms** | 173.7 ms | 38.4 ms |
| Change one field of 1000 loaded rows, save them together | 0.7 ms | **4.4 ms** | 9.0 ms | 16.4 ms |
| Load 100 authors with their 10 posts | 0.7 ms | **1.4 ms** | 5.5 ms | 3.9 ms |

Lower is better; the fastest ORM is in bold.

How each ORM is used, following its documentation:

| Workload | LunarPhaseORM | SQLAlchemy | Tortoise ORM |
|---|---|---|---|
| Insert one by one | `create()` | `add()` + `flush()`, so each row is inserted and gets its id at once | `create()` |
| Bulk insert | `bulk_create(dicts)` | `insert(Model).returning(Model)` with dicts | `bulk_create(objects)` |
| Load rows | `all()` | `session.scalars(select(Model))` | `all()` |
| By primary key | `where(id=...).first()` | `session.get()` in a new session | `get(id=...)` |
| Update each | `save()` per object (changed column only) | `flush()` per object | `save()` per object (every column) |
| Update together | `UnitOfWork` commit (or `bulk_update()`) | change the objects, then `commit()` | `bulk_update(objects, fields=["qty"])` |
| Relations | `with_relations("posts")` | `selectinload(Author.posts)` | `prefetch_related("posts")` |

SQLAlchemy uses `AsyncSession(expire_on_commit=False)`, as its asyncio documentation recommends. The "save them together" floor is one `executemany`.

What the numbers show:

- **Update together:** the unit of work commit groups the changed rows into one batched `UPDATE` (`executemany`), as SQLAlchemy's does, with less work per object: 3.7 µs on top of the driver, against 8.3 µs for SQLAlchemy. Tortoise's `bulk_update()` builds `CASE` statements. Before this batching, LunarPhaseORM needed 33.6 ms here, one statement per object.
- **Saving rows one by one** (insert or update) is dominated by the driver: each statement is one round trip to aiosqlite's thread. SQLAlchemy additionally flushes its unit of work for every object.
- Per row or query, LunarPhaseORM adds between 0.6 µs (loading a row) and 13 µs (a lookup by primary key) on top of the driver.

The CI job "Benchmarks vs other ORMs" runs the script on every push and pull request (pinned versions in `benchmarks/requirements-compare.txt`) and shows the table on the run's summary page. Shared CI machines are noisy, so the job reports the numbers but never fails because of them.

---

## 💻 Reproduce

```bash
maturin develop --release --extras test
python benchmarks/orm_benchmark.py          # Markdown table
python benchmarks/orm_benchmark.py --json   # raw numbers

pip install -r benchmarks/requirements-compare.txt
python benchmarks/compare_orms.py           # compared with SQLAlchemy and Tortoise ORM
```

To get the "before" columns, check out commit `37c30c0` and run the same script against it. Use `LUNARPHASE_DISABLE_RUST=1` for the Python-tracker column.

> Results depend on CPU, Python build, database and system load. Compare versions on the same machine with the same script.
