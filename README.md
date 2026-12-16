<div align="center">
  <img width="220" height="220" alt="LunarPhaseORM logo" src="https://github.com/user-attachments/assets/32b24c36-eb89-4736-b288-9745280f78c5" />

  # 🌖 LunarPhaseORM

  > **Smart Sync. Zero N+1. High-Performance Python & Rust ORM.**

  [![PyPI version](https://img.shields.io/pypi/v/lunarphase-orm.svg?color=blue&nocache=1)](https://pypi.org/project/lunarphase-orm/)
  [![PyPI Downloads](https://static.pepy.tech/personalized-badge/lunarphase-orm?period=total&units=INTERNATIONAL_SYSTEM&left_color=BLACK&right_color=GREEN&left_text=downloads)](https://pepy.tech/projects/lunarphase-orm)
  [![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
  [![Rust Engine](https://img.shields.io/badge/core-Rust%20%2F%20PyO3-orange.svg)](https://www.rust-lang.org/)
  [![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
  [![Coverage](https://img.shields.io/badge/coverage-88%25-brightgreen.svg)](tests)

</div>

---

**LunarPhaseORM** is an async-first Object-Relational Mapper built for high-throughput applications where database performance and memory efficiency matter. It combines the developer ergonomics of **Active Record** (`user.save()`) with the safety of **Data Mapper & Unit of Work**, plus a native **Rust extension (`PyO3`/`maturin`)** for schema diffing.

---

## ✨ Key Features

- 🚀 **Measured Performance**: Several design choices keep the ORM layer thin. On SQLite, the ORM adds under 1 µs per row on top of the driver. See [BENCHMARK.md](BENCHMARK.md) for the method and the numbers.
  - Field values are plain attributes: reading one takes about 0.03 µs, and an instance uses about 233 bytes.
  - Each model gets a generated hydrator that reads driver rows directly.
  - Each SQLite statement takes a single worker-thread round trip.
- ⚡ **Zero N+1 in Loops**: Accessing a relation on one instance from a query result loads it for every instance in that result with a single `WHERE ... IN (...)` query ("sibling loading"). A plain `for author in authors: await author.posts` therefore runs 2 queries, not N+1. Concurrent access (`asyncio.gather`) is coalesced the same way, and `with_relations("posts.comments")` eager-loads up front, nested relations included. Many-to-many relations (`BelongsToMany`) go through a pivot table, with `attach()` / `detach()` / `sync()`.
- 🎯 **Precise Dirty Tracking**: `await user.save()` compares the attributes with a snapshot taken at load/save time, so the `UPDATE` covers only modified columns. In-place changes such as `user.tags.append(...)` are detected too, and when nothing changed no SQL runs at all.
- 🛡️ **Type-Safe Query Builder**: Fluent API with native Python operator overloading (`User.age > 18`) producing AST query nodes cleanly.
- 🔄 **Unit of Work & Session Transactions**: Guarantees object identity via `IdentityMap` and provides atomic transaction blocks (`async with session.begin()`) with automatic rollback on failure. Nested `engine.transaction()` blocks are savepoints.
- 🪝 **Model Hooks & Soft Deletes**: `before_save`, `after_create`, `before_delete`, ... as plain or `async` methods, and `SoftDeletes` models whose deleted rows stay in the table but out of every query.
- 🌐 **Web Framework Integration**: FastAPI, Starlette, Litestar and Sanic. Each request gets its own Unit of Work, committed before the response is sent, and `Model.to_pydantic()` generates request/response schemas. See [Web Frameworks](docs/en/web-frameworks.md).
- 🛠 **CLI Auto-Migration System**: Automated database schema diffing and reversible DDL script generation (`lunarphase make:migration`, `migrate`, `rollback`, `reset`, `refresh`, `fresh`, `status`, with Laravel-style batches), including `FOREIGN KEY` constraints with `ON DELETE CASCADE` / `SET NULL` / `RESTRICT` from `ForeignKeyField`, indexes and changed columns. Seeders and model factories fill the database (`make:seeder`, `db:seed`).

---

## 📦 Installation

Install LunarPhaseORM from PyPI:

```bash
pip install lunarphase-orm               # SQLite support (aiosqlite) included
pip install "lunarphase-orm[postgres]"   # + asyncpg for PostgreSQL
pip install "lunarphase-orm[mysql]"      # + aiomysql for MySQL
pip install "lunarphase-orm[fastapi]"    # + FastAPI integration (includes Pydantic)
pip install "lunarphase-orm[litestar]"   # + Litestar plugin
pip install "lunarphase-orm[sanic]"      # + Sanic integration
pip install "lunarphase-orm[pydantic]"   # + Model.to_pydantic() only
```

Or build locally with **Maturin**:

```bash
git clone https://github.com/LunarPy-Labs/LunarPhaseORM.git
cd LunarPhaseORM
python3 -m venv .venv
source .venv/bin/activate
pip install maturin
maturin develop --extras test   # builds the Rust core + installs test dependencies
# add ",test-integrations" to also run the FastAPI / Litestar / Sanic tests

pytest --benchmark-disable                              # with the Rust core
LUNARPHASE_DISABLE_RUST=1 pytest --benchmark-disable    # pure-Python fallback
```

---

## ⚡ Quick Start

```python
import asyncio
from lunarphase import (
    Model,
    PrimaryKeyField,
    StringField,
    IntegerField,
    HasMany,
    BelongsTo,
    create_engine,
    UnitOfWork,
)

# 1. Define Models
class Author(Model):
    __tablename__ = "authors"
    id = PrimaryKeyField()
    name = StringField()
    posts = HasMany(lambda: Post, foreign_key="author_id")

class Post(Model):
    __tablename__ = "posts"
    id = PrimaryKeyField()
    title = StringField()
    author_id = IntegerField()
    author = BelongsTo(Author, foreign_key="author_id")

async def main():
    # 2. Connect Database Engine (SQLite, Postgres, MySQL)
    engine = create_engine("sqlite:///:memory:")

    # Setup Tables
    await engine.execute("CREATE TABLE authors (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(255));")
    await engine.execute("CREATE TABLE posts (id INTEGER PRIMARY KEY AUTOINCREMENT, title VARCHAR(255), author_id INTEGER);")

    # 3. Create Record
    author = await Author.create(name="Arthur Conan Doyle")

    # 4. Create Related Record
    await Post.create(title="A Study in Scarlet", author_id=author.id)
    await Post.create(title="The Sign of the Four", author_id=author.id)

    # 5. Access Relations (eager-loaded: 1 query for all authors' posts)
    authors = await Author.with_relations("posts").all()
    for fetched_author in authors:
        print(f"Author: {fetched_author.name}")
        for p in await fetched_author.posts:  # served from memory, no query
            print(f" - Post: {p.title}")

    # 6. Precise Dirty Tracking Update
    fetched_author = authors[0]
    fetched_author.name = "Sir Arthur Conan Doyle"
    await fetched_author.save() # Updates ONLY 'name' column in SQL!

    # 7. Close the connection (or use `async with create_engine(...) as engine:`)
    await engine.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
```

---

## 📊 Comparison Matrix

| Feature | 🌖 LunarPhaseORM | 🐍 SQLAlchemy (v2.0) | 🐢 Tortoise ORM |
|---|---|---|---|
| **Primary Architecture** | **Hybrid** (AR + Data Mapper) | Data Mapper | Active Record |
| **Instance State & RAM** | **Plain attributes + tuple snapshot (~233 B/instance)** | Heavy Python Object Graph | Python Dict |
| **N+1 Query Resolution** | **Automatic (Zero N+1 Engine)** | Manual (`joinedload`) | Manual (`prefetch`) |
| **Dirty Attribute Diffing** | **Snapshot diff (changed columns only)** | Unit of Work History | Basic re-save |
| **SQL Query Compilation** | **Expression tree, dialect-aware (SQLite / PostgreSQL / MySQL)** | Python AST | PyPika |
| **Async Support** | Native Async First | Async Extension | Native Async |

---

## 🛠 CLI Migration Commands

LunarPhaseORM includes a command-line tool for managing schema migrations. Point it at your database and your models module (flags or environment variables):

```bash
export LUNARPHASE_DATABASE_URL="sqlite:///app.db"   # or --database-url
export LUNARPHASE_MODELS="myapp.models"             # or --models (make:migration only)

# Check migration status
lunarphase status

# Generate a new DDL schema migration file
lunarphase make:migration "create_users_table"

# Apply pending migrations
lunarphase migrate

# Roll back the last batch (everything the last `migrate` applied)
lunarphase rollback               # also: rollback --step 2, rollback --batch 3

# Roll back everything / roll back and migrate again / drop every table and migrate
lunarphase reset
lunarphase refresh                # also: refresh --step 1
lunarphase fresh                  # asks for confirmation; --force in scripts

# Seeders in seeders/; db:seed runs DatabaseSeeder in one transaction
lunarphase make:seeder DatabaseSeeder
lunarphase db:seed                # also: --class UserSeeder; fresh --force --seed
```

Laravel-style names work too: `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `migrate:status`, `seed`.

---

## 🗺 Development Roadmap

LunarPhaseORM is developed in structured milestone phases. Core phases 1 through 5 are completed in `v0.1.0`, with advanced phases planned through `v1.0.0 Stable`:

- ✅ **Phases 1 - 5 (Completed - v0.1.0)**: Core Descriptors, Multi-driver Async Engines, N+1 Auto-Batching, Rust Snapshot Isolation & Dirty Tracking, CLI Auto-Migrations.
- 🔷 **Phase 6 (Sep - Oct 2026)**: Native Rust PostgreSQL/MySQL drivers (`sqlx`) & Connection Pool engine.
- ✅ **Phase 7 (released in v1.0.0)**: Advanced query constructs (`OR` / `NOT`, `GROUP BY`, `HAVING`, set operations, CTEs) & JSON path query operators.
- ✅ **Phase 8 (released in v1.0.0)**: Framework integrations: request-scoped Unit of Work for FastAPI, Starlette, Litestar and Sanic, plus Pydantic v2 schemas.
- ✅ **Phase 9 (released in v1.0.0)**: Production readiness: indexes and unique constraints, migrations that detect changed columns, SQL logging, type hints, seeders and factories, model hooks and soft deletes, many-to-many relations, nested eager loading and savepoints. Also: connection pool settings, read replicas, and a CI benchmark against SQLAlchemy and Tortoise ORM.

For full timeline details, research disclaimers, and milestone tracking, see [ROADMAP.md](ROADMAP.md).

---

## 📖 Full Documentation & Benchmarks

For in-depth technical documentation, API references, and advanced usage patterns, read [DOCUMENTATION.md](DOCUMENTATION.md).
For detailed empirical benchmark reports, execution speeds, and memory metrics, read [BENCHMARK.md](BENCHMARK.md).
For release notes and upgrade instructions (including the breaking changes in 0.2.0 and 1.0.0), read [CHANGELOG.md](CHANGELOG.md).

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).
