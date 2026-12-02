# Cheat sheet

Kode yang paling sering dipakai dalam satu halaman, supaya kamu bisa mencarinya dengan cepat. Setiap potongan kode Python di sini berasal dari satu script yang dijalankan oleh test suite, jadi semuanya berjalan persis seperti yang ditampilkan. Setiap bagian punya link ke panduan yang berisi detailnya.

---

## Instal dan terhubung {#install-and-connect}

```bash
pip install lunarphase-orm                 # SQLite included
pip install "lunarphase-orm[postgres]"     # PostgreSQL
pip install "lunarphase-orm[mysql]"        # MySQL
pip install "lunarphase-orm[fastapi]"      # FastAPI integration and Pydantic schemas
```

```python
--8<-- "docs_src/reference/cheatsheet.py:connect"
```

[Terhubung ke database](getting-started.md)

## Model {#models}

```python
--8<-- "docs_src/reference/cheatsheet.py:models"
```

Jenis field: `StringField`, `IntegerField`, `FloatField`, `BooleanField`, `DateTimeField`, `JSONField`, `ForeignKeyField`, `PrimaryKeyField`. Opsi: `nullable`, `default`, `unique`, `index`, `primary_key`. Relasi: `BelongsTo`, `HasMany`, `HasOne`, `BelongsToMany`. Hook: `before_` / `after_` + `save`, `create`, `update`, `delete`, `restore`.

[Model dan field](models-and-fields.md) · [Relasi](relations-and-batching.md)

## Migrasi dan CLI {#migrations-and-the-cli}

```bash
export LUNARPHASE_DATABASE_URL=sqlite:///app.db   # or --database-url on each command
export LUNARPHASE_MODELS=myapp.models             # or --models

lunarphase make:migration add_comments    # compare models with the database, write a file
lunarphase migrate                        # apply pending migrations (one batch)
lunarphase status                         # applied and pending migrations
lunarphase rollback                       # undo the last batch (--step N, --batch N)
lunarphase fresh --force --seed           # development only: drop every table, migrate, seed
lunarphase make:seeder DatabaseSeeder     # seeders/database_seeder.py
lunarphase db:seed                        # run DatabaseSeeder (--class Name)
```

[Migrasi, seeder, dan CLI](migrations-cli.md)

## Membuat {#create}

```python
--8<-- "docs_src/reference/cheatsheet.py:create"
```

## Membaca {#read}

```python
--8<-- "docs_src/reference/cheatsheet.py:read"
```

## Menyaring {#filter}

```python
--8<-- "docs_src/reference/cheatsheet.py:filter"
```

[Query: menyaring](query-builder.md#filtering)

## Mengurutkan, membatasi, memilih kolom {#sort-limit-select}

```python
--8<-- "docs_src/reference/cheatsheet.py:sort"
```

## Aggregate dan pengelompokan {#aggregates-and-grouping}

```python
--8<-- "docs_src/reference/cheatsheet.py:aggregate"
```

[Query: aggregate](query-builder.md#aggregates-and-grouping)

## Mengubah {#update}

```python
--8<-- "docs_src/reference/cheatsheet.py:update"
```

## Menghapus {#delete}

```python
--8<-- "docs_src/reference/cheatsheet.py:delete"
```

## Relasi {#relations}

```python
--8<-- "docs_src/reference/cheatsheet.py:relations"
```

Loop pada hasil sebuah query memuat relasi untuk semua object di hasil itu dengan satu query (sibling loading), jadi tidak terjadi query N+1. [Relasi](relations-and-batching.md)

## Many-to-many {#many-to-many}

```python
--8<-- "docs_src/reference/cheatsheet.py:many_to_many"
```

## Transaksi {#transactions}

```python
--8<-- "docs_src/reference/cheatsheet.py:transaction"
```

## Unit of Work {#unit-of-work}

```python
--8<-- "docs_src/reference/cheatsheet.py:unit_of_work"
```

[Transaksi dan Unit of Work](unit-of-work.md)

## Soft delete {#soft-deletes}

```python
--8<-- "docs_src/reference/cheatsheet.py:soft_delete"
```

## SQL mentah {#raw-sql}

```python
--8<-- "docs_src/reference/cheatsheet.py:raw"
```

Tulis placeholder `?` di semua database, dan kirim nilainya sebagai parameter.

## Factory {#factories}

```python
--8<-- "docs_src/reference/cheatsheet.py:factories"
```

`await AuthorFactory.create()`, `create_many(n)`, `make()` (tidak disimpan). [Seeder dan factory](migrations-cli.md#seeders-and-factories)

## Schema Pydantic {#pydantic-schemas}

```python
--8<-- "docs_src/reference/cheatsheet.py:pydantic"
```

## FastAPI {#fastapi}

```python
--8<-- "docs_src/tutorial/blog/main.py:app"
```

```python
--8<-- "docs_src/tutorial/blog/main.py:update"
```

`setup()` memberi setiap request Unit of Work-nya sendiri, yang di-commit sebelum respons dikirim. [Framework web](web-frameworks.md) · [Tutorial bab 8](tutorial/08-web-api.md)
