# Arsitektur inti

Halaman ini menjelaskan cara LunarPhaseORM menyimpan state model, mengubah baris database menjadi object, berkomunikasi dengan driver database, dan di mana peran extension native Rust. Angka-angka performanya berasal dari [BENCHMARK.md](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/BENCHMARK.md).

---

## Lapisan {#layers}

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

## Module {#modules}

| Module | Tanggung jawab | Class dan function utama |
|---|---|---|
| `lunarphase.core.model` | Model, API Active Record, hook, soft delete | `Model`, `ModelBase`, `SoftDeletes` |
| `lunarphase.core.fields` | Descriptor field (kolom) dan index | `StringField`, `IntegerField`, ..., `ForeignKeyField`, `Index` |
| `lunarphase.core.ast` | Pohon ekspresi untuk kondisi, aritmetika, dan aggregate | `ColumnRef`, `BinaryOp`, `BooleanOp`, `Func`, `Count`, `Raw` |
| `lunarphase.core.relations` | Relasi, sibling loading, dan eager loading | `HasMany`, `HasOne`, `BelongsTo`, `BelongsToMany` |
| `lunarphase.core.uow` | Unit of Work dan identity map | `UnitOfWork`, `IdentityMap` |
| `lunarphase.query.builder` | Menyusun query dan meng-compile-nya ke SQL milik setiap dialect | `QueryBuilder`, `CompoundQuery`, `CTE` |
| `lunarphase.query.batcher` | Menggabungkan pemuatan relasi yang berjalan bersamaan | `DeferredAutoBatcher` |
| `lunarphase.db.engine` | Engine, koneksi, transaksi, pool, dan replica | `create_engine`, `DatabaseEngine`, `SQLiteEngine`, `PostgresEngine`, `MySQLEngine` |
| `lunarphase.migrations` | Membaca schema dari database, membandingkannya (diff), dan menjalankan migrasi | `MigrationDiff`, `SchemaExtractor`, `MigrationRunner` |
| `lunarphase.seeding` | Factory dan seeder | `Factory`, `Seeder` |
| `lunarphase.integrations` | Schema Pydantic dan integrasi dengan framework web | `asgi`, `fastapi`, `litestar`, `sanic`, `pydantic` |
| `lunarphase.cli` | Perintah `lunarphase` | `cli_entrypoint` |
| `lunarphase.core.state` | State tracker yang sudah deprecated, dihapus di 1.0.0 | |

---

## State instance dan pelacakan perubahan {#instance-state-and-dirty-tracking}

Nilai field adalah atribut instance biasa. `FieldDescriptor` adalah descriptor *non-data*: ia punya `__get__` tapi tidak punya `__set__`, jadi Python mengambil `user.age` langsung dari `__dict__` milik instance tanpa menjalankan kode ORM apa pun. Descriptor-nya hanya berjalan di level class (`User.age` mengembalikan field-nya, yang dipakai untuk menyusun query) atau ketika sebuah nilai tidak dimuat (ia mengembalikan `None`).

Setiap instance juga membawa `_snapshot`, sebuah tuple berisi nilai-nilai field seperti saat terakhir dimuat atau disimpan, dengan urutan yang sama dengan urutan field di model:

- Nilai immutable (`int`, `str`, `float`, `bool`, `None`, `bytes`, `datetime`) disimpan sebagai referensi.
- Nilai mutable (`dict`/`list` JSON, object buatan sendiri) di-deep-copy, jadi perubahan langsung di dalamnya, seperti `user.tags.append("x")`, tetap terdeteksi.
- Field yang tidak dimuat (misalnya dikecualikan oleh `select()`) ditandai sebagai tidak ada, dan hanya dilaporkan berubah kalau kamu mengisinya.

`save()` membandingkan atribut-atributnya dengan snapshot. Sebagian besar field yang tidak berubah masih merupakan object yang persis sama dengan yang tersimpan di snapshot, jadi field itu langsung dilewati lewat pemeriksaan identitas. Hanya kolom yang berubah yang masuk ke `UPDATE`, dan kalau tidak ada yang berubah, tidak ada SQL yang dijalankan. Perbandingannya memakai `==` milik Python, jadi mengubah `26` menjadi `"26"` dihitung sebagai perubahan.

Sebuah instance hasil hydration memakai sekitar 233 byte, dibandingkan 911 byte dengan desain `StateTracker` berbasis Rust sebelumnya.

---

## Hydration {#hydration}

Saat sebuah class model dibuat, metaclass-nya men-generate function hydrator untuk class itu. Ini teknik yang sama dengan yang dipakai `dataclasses` untuk `__init__`. Hydrator mengisi field-field dengan urutan yang tetap, memanggil konverter `from_db` hanya untuk field yang mendefinisikannya (JSON, boolean, datetime), dan menyusun tuple snapshot. Karena urutan pengisiannya tetap, semua instance dari satu model berbagi susunan key `__dict__` yang sama, sehingga ukurannya tetap kecil.

Query berjalan lewat `DatabaseEngine.fetch_rows()`. Method ini mengembalikan nama-nama kolom dan baris-baris milik driver itu sendiri, yang bisa diakses berdasarkan posisi: `sqlite3.Row`, `asyncpg.Record`, atau tuple untuk MySQL. Hydrator kedua di-generate untuk setiap susunan kolom dan membaca baris-baris itu berdasarkan posisi, jadi tidak ada dict yang dibuat untuk setiap baris. Di langkah yang sama, grup sibling milik hasil query ikut dipasang, yang nantinya dipakai oleh [sibling loading](relations-and-batching.md). Di dalam `async with uow.begin()`, baris-baris melewati identity map sebagai gantinya.

---

## Engine {#engines}

| Engine | Driver | Catatan |
|---|---|---|
| SQLite | `aiosqlite` | Satu koneksi yang dipakai bersama, ditambah lock yang mencegah task lain masuk ke transaksi yang sedang terbuka. Setiap perintah (execute, read, close) dijalankan dalam satu kali bolak-balik ke worker thread. |
| PostgreSQL | `asyncpg` | Connection pool. Placeholder `?` menjadi `$1`, `$2`, ... (literal dan komentar dilewati). Kolom `JSONField` bertipe `JSONB`. |
| MySQL | `aiomysql` | Connection pool. `?` menjadi `%s`, dan `%` literal menjadi `%%`. |

`engine.transaction()` memakai satu koneksi khusus selama blok itu berjalan (lewat `contextvars`), jadi setiap perintah di dalamnya berjalan secara atomik. `transaction()` yang bersarang membuka savepoint di koneksi itu. Perintah INSERT, UPDATE, dan DELETE disusun di Python dan di-cache per tabel, kumpulan kolom, dan dialect.

Engine yang dibuat dengan `replicas=[...]` menyimpan satu engine untuk setiap replica. `fetch_all()` / `fetch_rows()` miliknya mengirim perintah `SELECT` di luar transaksi ke replica-replica itu secara bergiliran (kecuali task-nya sudah menulis, dengan `sticky=True`), dan beralih ke replica berikutnya atau ke database utama kalau sebuah replica tidak bisa dihubungi. Lihat [Read replica](getting-started.md#read-replicas).

---

## Extension Rust {#the-rust-extension}

`_lunarphase_rs` di-build dengan PyO3 terhadap ABI yang stabil (`abi3-py39`), jadi satu wheel bisa dipakai di CPython 3.9 dan yang lebih baru.

- **`SchemaDiffEngine`** membandingkan metadata model dengan schema yang benar-benar ada di database untuk `lunarphase make:migration`.
- **`StateTracker`**, **`QueryCompiler`**, dan **`BatchAggregator`** sudah **deprecated** dan akan dihapus di 1.0.0. ORM ini tidak lagi memakainya; membuat salah satunya memunculkan `DeprecationWarning`, begitu juga memakai `lunarphase.core.state` (`PyStateTracker`, `create_state_tracker`, ...) atau `RustQueryCompiler` / `HAS_RUST_COMPILER`.
  - Pengukuran menunjukkan bahwa melintasi batas Python/Rust di setiap akses atribut, atau untuk tugas kecil seperti menyusun string, memakan biaya lebih besar daripada yang dihematnya. Detailnya ada di BENCHMARK.md.

Isi `LUNARPHASE_DISABLE_RUST=1` untuk berjalan tanpa extension. Semuanya, kecuali class-class Rust itu sendiri, punya implementasi Python murni, dan test suite berjalan di kedua mode.
