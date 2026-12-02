# 📊 LunarPhaseORM Performance Benchmarks

End-to-end measurements of the operations applications actually perform: reading and writing model attributes, hydrating query results, saving rows, and loading relations. The numbers come from [`benchmarks/orm_benchmark.py`](benchmarks/orm_benchmark.py), which you can run yourself.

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

## 💻 Reproduce

```bash
maturin develop --release --extras test
python benchmarks/orm_benchmark.py          # Markdown table
python benchmarks/orm_benchmark.py --json   # raw numbers
```

To get the "before" columns, check out commit `37c30c0` and run the same script against it. Use `LUNARPHASE_DISABLE_RUST=1` for the Python-tracker column.

> Results depend on CPU, Python build, database and system load. Compare versions on the same machine with the same script.
