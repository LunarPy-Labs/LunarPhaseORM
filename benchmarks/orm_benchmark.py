"""End-to-end ORM benchmark (the numbers in BENCHMARK.md come from this script).

    python benchmarks/orm_benchmark.py            # print a Markdown table
    python benchmarks/orm_benchmark.py --json     # machine-readable

Method:
- Micro operations: best of 5 runs of a tight loop, reported per operation.
- Database round trips (SQLite in-memory): median of 3,000 operations, so a
  busy machine does not skew the result.
- Memory: RSS growth while holding 100,000 hydrated instances, measured in a
  fresh subprocess before anything else runs. (tracemalloc is not used: it
  cannot see memory allocated by native extensions.)
"""
import asyncio
import json
import os
import platform
import resource
import sqlite3
import statistics
import subprocess
import sys
import time

from lunarphase import BooleanField, IntegerField, Model, StringField, create_engine


class User(Model):
    __tablename__ = "bench_users"
    name = StringField()
    email = StringField()
    age = IntegerField()
    active = BooleanField()


ROW = {"id": 1, "name": "Ada", "email": "ada@example.com", "age": 36, "active": 1}
SCHEMA = "CREATE TABLE bench_users (id INTEGER PRIMARY KEY, name TEXT, email TEXT, age INTEGER, active BOOLEAN)"


def per_op_us(fn, n):
    best = float("inf")
    for _ in range(5):
        start = time.perf_counter()
        fn(n)
        best = min(best, time.perf_counter() - start)
    return best / n * 1e6


def read_attrs(n):
    user = User.hydrate(ROW)
    for _ in range(n):
        user.name; user.age; user.email  # noqa: B018


def write_attr(n):
    user = User.hydrate(ROW)
    for i in range(n):
        user.age = i


def hydrate(n):
    for _ in range(n):
        User.hydrate(ROW)


def build_query(n):
    for _ in range(n):
        User.where(User.age > 18, active=True).order_by("name").limit(10)._compile_sql()


async def database_ops():
    engine = create_engine("sqlite:///:memory:")
    await engine.execute(SCHEMA)
    for i in range(20000):
        await engine.execute(
            "INSERT INTO bench_users (name, email, age, active) VALUES (?, ?, ?, ?)", (f"u{i}", f"u{i}@x.io", i % 90, 1)
        )
    result = {}

    best = float("inf")
    for _ in range(5):
        start = time.perf_counter()
        users = await User.all()
        best = min(best, time.perf_counter() - start)
    result["all_20k_rows_ms"] = best * 1000

    samples = []
    for user in users[:3000]:
        user.age = user.age + 1
        start = time.perf_counter()
        await user.save()
        samples.append(time.perf_counter() - start)
    result["save_update_us"] = statistics.median(samples) * 1e6

    samples = []
    for i in range(3000):
        start = time.perf_counter()
        await User.create(name="n", email="e", age=i, active=False)
        samples.append(time.perf_counter() - start)
    result["create_us"] = statistics.median(samples) * 1e6

    samples = []
    for i in range(3000):
        start = time.perf_counter()
        await User.where(id=i + 1).first()
        samples.append(time.perf_counter() - start)
    result["get_by_id_us"] = statistics.median(samples) * 1e6
    await engine.disconnect()
    return result


def memory_child():
    rows = [{"id": i, "name": f"user{i}", "email": f"u{i}@x.io", "age": i % 90, "active": 1} for i in range(100_000)]
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    keep = [User.hydrate(row) for row in rows]
    after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    scale = 1 if sys.platform == "darwin" else 1024  # macOS reports bytes, Linux KiB
    print((after - before) * scale / len(keep))


def main():
    if "--memory-child" in sys.argv:
        memory_child()
        return
    results = {
        "read_3_attrs_us": per_op_us(read_attrs, 200_000),
        "write_attr_us": per_op_us(write_attr, 200_000),
        "hydrate_row_us": per_op_us(hydrate, 100_000),
    }
    create_engine("sqlite:///:memory:")  # query compilation needs a dialect
    results["build_query_us"] = per_op_us(build_query, 20_000)
    results.update(asyncio.run(database_ops()))
    child = subprocess.run([sys.executable, __file__, "--memory-child"], capture_output=True, text=True, env=os.environ)
    results["memory_bytes_per_instance"] = float(child.stdout.strip())

    if "--json" in sys.argv:
        print(json.dumps(results))
        return
    print(f"Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}, {platform.machine()}\n")
    print("| Operation | Result |\n|---|---:|")
    labels = {
        "read_3_attrs_us": "Read 3 attributes", "write_attr_us": "Write 1 attribute",
        "hydrate_row_us": "Hydrate 1 row", "build_query_us": "Build + compile a query",
        "all_20k_rows_ms": "`all()` 20,000 rows", "save_update_us": "`save()` (UPDATE)",
        "create_us": "`create()` (INSERT)", "get_by_id_us": "`where(id=...).first()`",
        "memory_bytes_per_instance": "Memory per hydrated instance",
    }
    for key, label in labels.items():
        value = results[key]
        unit = "ms" if key.endswith("_ms") else "bytes" if key.startswith("memory") else "µs"
        print(f"| {label} | {value:,.2f} {unit} |" if unit != "bytes" else f"| {label} | {value:,.0f} {unit} |")


if __name__ == "__main__":
    main()
