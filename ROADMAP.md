# LunarPhaseORM Roadmap

This document outlines the development roadmap, timeline matrix, and future milestones for **LunarPhaseORM**.

> [!NOTE]
> **Disclaimer & Research Flexibility**: This roadmap is a living document. Target timelines, planned features, and release milestones are subject to change over time based on ongoing research, architectural benchmarks, database driver evolutions, and community feedback.

---

## 📅 Timeline & Status Overview

```
2026                                                              2027
May - Jun               Jul - Aug           Sep - Oct           Nov - Dec           Jan - Feb
[=== Phases 1 - 2 ===]>[=== Phases 3 - 5 =]>[=== Phase 6 ===]--->[=== Phase 7 ===]--->[=== Phase 8 - 9 ===]
  (Core & AST            (Auto-Batching,     (Rust Drivers &     (Advanced Queries   (FastAPI Integration
   Query Compiler)        UoW, CLI Migr.)     Connection Pool)    & JSON Path)        & v1.0.0 Release)
```

---

## Core Roadmap Matrix (Blueprint Phases 1 - 5)

| Phase | Core Module | Deliverables & Features | Timeline / Target Status |
|---|---|---|---|
| **Phase 1** | **Core Descriptors & AST** | Metaclass parsing (`ModelBase`), `FieldDescriptor`, operator overloading (`==`, `!=`, `>`, `<`, `in_`, `like`, etc.), AST Query Compiler for SQLite. | ✅ **SELESAI** *(Start: Mei 2026 - Done: Juni 2026)* |
| **Phase 2** | **Async Drivers & Query Chaining** | Multi-driver engine abstraction (`aiosqlite`, `asyncpg`, `aiomysql`), fluent query chaining API (`where()`, `or_where()` *(delivered in v1.0.0)*, `limit()`, `offset()`, `order_by()`, `count()`, `exists()`, `paginate()`). | ✅ **SELESAI** *(Start: Juni 2026 - Done: Juli 2026)* |
| **Phase 3** | **Auto-Batching & Relations** | N+1 Query Resolver via `DeferredAutoBatcher` micro-task event loop flushing (`loop.call_soon()`), relational descriptors `HasMany`, `BelongsTo`, `HasOne`, and eager loading (`with_relations()`). | ✅ **SELESAI** *(Start: Juli 2026 - Done: Juli 2026)* |
| **Phase 4** | **Dirty Tracking & Unit of Work** | Rust-accelerated `StateTracker` Snapshot Isolation diffing, precise `UPDATE` execution (modifying only dirty columns), `IdentityMap`, and atomic `UnitOfWork` session transaction manager with automatic rollback. | ✅ **SELESAI** *(Start: Juli 2026 - Done: Agustus 2026)* |
| **Phase 5** | **CLI Auto-Migration System** | Real-time Python Model AST vs Database Schema comparison via Rust `SchemaDiffEngine`, auto-generating reversible `upgrade()` and `downgrade()` DDL scripts, and terminal CLI tool (`lunarphase`). | ✅ **SELESAI** *(Start: Agustus 2026 - Done: Agustus 2026)* |

---

## Future Roadmap & Beyond (v0.2.0 - v1.0.0+)

### 🔷 Phase 6: Advanced Connection Pooling & Native Rust Drivers (v0.2.0)
- **Target Timeline**: September 2026 – Oktober 2026 *(1.5 - 2 Bulan)*
- [ ] Native Rust PostgreSQL driver binding (`tokio-postgres` / `sqlx`) directly inside `_lunarphase_rs`.
- [ ] Built-in connection pool manager with dynamic scaling, health checks, and reconnect backoff.
- [ ] Read/Write replica routing support.

### 🔷 Phase 7: Advanced Query Operators & JSON Aggregations (v1.0.0)
- **Target Timeline**: November 2026 – Desember 2026 *(1 - 1.5 Bulan)*
- **Status**: ✅ Released in v1.0.0 (2026-12-16)
- [x] Boolean logic: `OR` / `NOT` and grouping (`|`, `&`, `~`, `or_where()`, `and_()` / `or_()` / `not_()`).
- [x] Aggregations: `GROUP BY`, `HAVING`, `DISTINCT`, `COUNT` / `SUM` / `AVG` / `MIN` / `MAX`, `values()`.
- [x] Bulk writes: `bulk_create()`, `query.update()`, `query.delete()`.
- [x] Subqueries and raw SQL expression blending (`in_(subquery)`, `Raw(...)`, `Model.raw()`).
- [x] Automatic batching of relation access in sequential loops ("sibling loading").
- [x] `UNION` / `UNION ALL` / `INTERSECT` / `EXCEPT`, and CTEs (`WITH`, including `WITH RECURSIVE`).
- [x] JSON path query operators (`json_extract` / `jsonb #>` / `JSON_EXTRACT`, per dialect).

### 🔷 Phase 8: Web Framework Integrations & Middlewares (v1.0.0)
- **Target Timeline**: Januari 2027 *(1 Bulan)*
- **Status**: ✅ Released in v1.0.0 (2026-12-16)
- [x] Request-scoped `UnitOfWork` ASGI middleware that commits before the response is sent; works with **Starlette** and any ASGI framework.
- [x] FastAPI integration (`pip install "lunarphase-orm[fastapi]"`) with request-scoped `UnitOfWork` sessions.
- [x] Integrations for **Litestar** (`LunarPhasePlugin`) and **Sanic** (`setup(app)`).
- [x] Pydantic v2 automatic schema generation from `Model` classes (`Model.to_pydantic()`).

### 🔷 Phase 9: Production Readiness (v1.0.0 STABLE)
- **Target Timeline**: Februari 2027 – Maret 2027 *(1 - 1.5 Bulan)*
- **Status**: ✅ Released in v1.0.0 (2026-12-16)
- The original plan (SIMD JSON and zero-copy row parsing in Rust) was dropped. Rows arrive from the Python drivers (asyncpg, aiomysql, aiosqlite) as Python objects, so there is no binary row data for Rust to parse. The benchmarks also showed that crossing the Python/Rust boundary costs more than the ORM-level work it would speed up (see BENCHMARK.md). Phase 9 instead completes the features a 1.0 release needs.
- **Priority 1:**
  - [x] `unique=True` / `index=True` on fields and composite indexes (`__indexes__`), created and dropped by migrations.
  - [x] Migrations detect changed columns (type, nullability, default): `ALTER COLUMN` on PostgreSQL, `MODIFY COLUMN` on MySQL, a safe table rebuild on SQLite.
  - [x] SQL logging: `create_engine(url, echo=True)` and the `lunarphase.sql` logger.
  - [x] `py.typed` and type hints for editors and type checkers.
- **Priority 2:**
  - [x] Seeders and factories (`make:seeder`, `db:seed`).
  - [x] Model hooks (`before_save`, `after_delete`, ...) and soft deletes.
  - [x] `BelongsToMany` (pivot tables) and nested eager loading (`with_relations("posts.comments")`).
  - [x] Savepoints for nested transactions.
- **Priority 3:**
  - [x] Connection pool settings and read replicas.
  - [x] Benchmark suite against other ORMs in CI.
  - [x] Remove the unused Rust classes (`StateTracker`, `QueryCompiler`, `BatchAggregator`), deprecated first and removed in 1.0.0.

---

## 🤝 Contributing

We welcome community feedback and contributions! If you have feature requests or proposals for future phases, please open an issue or pull request on GitHub.
