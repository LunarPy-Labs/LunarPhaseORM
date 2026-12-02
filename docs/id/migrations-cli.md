# Migrasi, seeder, dan CLI

**Migrasi** menjaga tabel-tabel di database-mu tetap sesuai dengan model-modelmu, **seeder** mengisi database dengan data, dan **perintah `lunarphase`** menjalankan keduanya. Panduan ini membahas perintah itu, cara membuat dan menjalankan migrasi, perubahan apa saja yang terdeteksi di setiap database, cara menulis migrasi sendiri, serta seeder dan factory.

!!! tip "Baru mengenal LunarPhaseORM?"

    Tutorial memperkenalkan migrasi di [bab 2](tutorial/02-models-and-migrations.md), mengubahnya di [bab 6](tutorial/06-changing-models.md), dan menambahkan seeder serta factory di [bab 9](tutorial/09-testing.md).

---

## Perintah `lunarphase` {#the-lunarphase-command}

### Konfigurasi {#configuration}

Setiap perintah perlu tahu database mana yang dipakai; `make:migration` juga perlu tahu di mana model-modelmu berada. Atur keduanya lewat flag atau environment variable:

| Flag | Environment variable | Kegunaan |
|---|---|---|
| `--database-url`, `-d` | `LUNARPHASE_DATABASE_URL` | URL database, misalnya `sqlite:///app.db`, `postgresql://user:pass@host/db`, `mysql://user:pass@host/db` |
| `--models`, `-m` (bisa diulang) | `LUNARPHASE_MODELS` (dipisahkan koma) | Module (satu atau lebih) yang bisa di-import dan berisi model-modelmu, misalnya `myapp.models` |
| `--migrations-dir` | `LUNARPHASE_MIGRATIONS_DIR` | Folder tempat file migrasi disimpan (default: `migrations`) |
| `--seeders-dir` | `LUNARPHASE_SEEDERS_DIR` | Folder tempat seeder disimpan (default: `seeders`) |
| `--echo` | | Mencetak setiap perintah SQL |

```bash
lunarphase make:migration create_users_table --models myapp.models --database-url sqlite:///app.db
lunarphase migrate --database-url sqlite:///app.db
```

- Module di-import dari direktori saat ini, jadi jalankan perintahnya di folder proyekmu.
- Perintahnya keluar dengan status `0` kalau berhasil, `1` kalau perintahnya gagal, dan `2` kalau ada error konfigurasi, jadi script bisa berhenti saat terjadi kegagalan.

### Daftar perintah {#commands}

| Perintah | Fungsinya |
|---|---|
| `lunarphase status` | Menampilkan migrasi yang sudah diterapkan (beserta batch dan waktunya) dan yang masih pending |
| `lunarphase make:migration <name>` | Membandingkan model dengan database, lalu menulis file migrasi |
| `lunarphase migrate` | Menerapkan semua migrasi yang pending sebagai satu batch (`--step`: masing-masing satu batch) |
| `lunarphase rollback` | Membatalkan batch terakhir (`--step N`: N migrasi terakhir, `--batch N`: batch N) |
| `lunarphase reset` | Membatalkan semua migrasi |
| `lunarphase refresh` | `reset` (atau `rollback --step N`), lalu `migrate` |
| `lunarphase fresh` | Menghapus **semua tabel** di database, lalu `migrate` |
| `lunarphase make:seeder <Name>` | Membuat file seeder di `seeders/` |
| `lunarphase db:seed` | Menjalankan `DatabaseSeeder` (`--class Name`: seeder lain) dalam satu transaksi |

- `migrate`, `refresh`, dan `fresh` menerima `--seed` untuk menjalankan `DatabaseSeeder` sesudahnya, atau `--seeder Name` untuk seeder lain.
- Nama-nama dari Laravel juga diterima sebagai alias: `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `migrate:status`, dan `seed` untuk `db:seed`.

---

## Membuat migrasi {#generating-a-migration}

```bash
lunarphase make:migration add_comments
```

`make:migration` membaca model-modelmu serta tabel, kolom, foreign key, dan index yang ada di database saat ini, lalu menulis SQL yang mengubah yang satu menjadi yang lain:

| Perubahan model | SQL yang dibuat |
|---|---|
| Model baru | `CREATE TABLE`, beserta index dan foreign key-nya |
| Field baru | `ADD COLUMN` (field `NOT NULL` tanpa default ditambahkan sebagai nullable dulu, [lihat di bawah](#adding-a-not-null-column-to-a-table-with-rows)) |
| Field yang dihapus | `DROP COLUMN`, yang ikut menghapus datanya (SQLite butuh versi 3.35 atau lebih baru) |
| Tipe, `nullable`, atau `default` yang berubah | `ALTER COLUMN` / `MODIFY COLUMN`, atau tabelnya dibangun ulang di SQLite ([Kolom yang berubah](#changed-columns)) |
| Foreign key baru, berubah, atau dihapus | [Foreign key di migrasi](#foreign-keys-in-migrations) |
| Index baru, berubah, atau dihapus | [Index di migrasi](#indexes-in-migrations) |
| Tidak ada | `No schema changes detected.`, dan tidak ada file yang dibuat |

!!! warning "Selalu baca migrasi yang dibuat otomatis sebelum menjalankannya"

    - **Mengganti nama field** terlihat seperti menghapus satu field lalu menambahkan field lain: migrasinya menambahkan kolom baru dan menghapus kolom lama, **beserta datanya**. Edit file-nya supaya kolomnya cukup diganti namanya (`ALTER TABLE books RENAME COLUMN title TO name`), atau tulis migrasinya sendiri.
    - **Menghapus model** tidak menyentuh tabelnya: tabel milik model yang tidak lagi kamu sertakan tidak pernah dihapus. Kalau memang ingin tabel itu hilang, hapus lewat migrasi yang kamu tulis sendiri.

### File migrasi {#the-migration-file}

```python
"""
Migration generated automatically by LunarPhaseORM
Timestamp: 1723872000
"""

# SQLite tables this migration rebuilds; `lunarphase migrate` runs it with
# foreign keys off and checks these tables before committing.
SQLITE_REBUILT_TABLES = []

async def upgrade(engine):
    sql_statements = ['CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(255) NOT NULL);']
    for sql in sql_statements:
        await engine.execute(sql)

async def downgrade(engine):
    sql_statements = ['DROP TABLE IF EXISTS users;']
    for sql in sql_statements:
        await engine.execute(sql)
```

- `upgrade(engine)` menerapkan perubahannya, dan `downgrade(engine)` membatalkannya.
- Nama file-nya diawali waktu file itu dibuat, jadi migrasi berjalan sesuai urutan pembuatannya.
- `SQLITE_REBUILT_TABLES` berisi daftar tabel yang dibangun ulang oleh sebuah migrasi di SQLite ([Membangun ulang tabel di SQLite](#sqlite-table-rebuilds)).

### SQL untuk satu jenis database {#sql-for-one-kind-of-database}

SQL-nya ditulis untuk database yang dibaca `make:migration`: `INTEGER PRIMARY KEY AUTOINCREMENT` di SQLite, `SERIAL PRIMARY KEY` di PostgreSQL, `INT AUTO_INCREMENT PRIMARY KEY` di MySQL, dan seterusnya. Karena itu, migrasi yang dibuat di SQLite akan gagal di PostgreSQL atau MySQL. Buat migrasimu di jenis database yang sama dengan yang dipakai saat deploy ([Menuju production](tutorial/10-production.md#migrasi-hanya-untuk-satu-jenis-database)).

### Menulis migrasi sendiri {#writing-a-migration-by-hand}

Untuk mengganti nama, mengubah data, dan apa pun yang tidak ditulis oleh generator, buat sendiri file di `migrations/`:

```python title="migrations/1796300000_fill_view_counts.py"
async def upgrade(engine):
    await engine.execute("UPDATE posts SET views = 0 WHERE views IS NULL")


async def downgrade(engine):
    pass   # nothing to undo
```

- Setiap file `.py` di folder itu (kecuali `__init__.py`) adalah migrasi, dan semuanya berjalan sesuai urutan nama file. Awali namanya dengan waktu Unix saat ini (`date +%s` di macOS dan Linux) supaya migrasinya berjalan setelah migrasi yang sudah ada.
- `engine` adalah engine database-nya: pakai `execute()`, `execute_many()`, dan `fetch_all()` ([Menjalankan SQL sendiri](getting-started.md#run-sql-yourself)). Model juga bisa dipakai.
- Tulis `downgrade()` supaya `rollback` bisa membatalkan migrasinya, atau biarkan kosong kalau memang tidak ada yang perlu dibatalkan.

---

## Menjalankan migrasi {#running-migrations}

```bash
lunarphase migrate
lunarphase status
```

- `migrate` menerapkan file yang belum pernah dijalankan, mulai dari yang paling lama, dan mencatat masing-masing di tabel `_lunarphase_migrations`, jadi menjalankannya lagi tidak melakukan apa-apa sampai ada file baru.
- Setiap migrasi berjalan di transaksinya sendiri, bersama catatannya, jadi migrasi yang gagal tidak meninggalkan perubahan setengah jadi dan menghentikan perintahnya (kecuali di MySQL, tempat `CREATE`, `ALTER`, dan `DROP` langsung di-commit secara implisit).
- Migrasi selalu berjalan di database utama, tidak pernah di read replica.

### Batch, `rollback`, `reset`, `refresh`, dan `fresh` {#batches-rollback-reset-refresh-and-fresh}

Setiap kali `lunarphase migrate` dijalankan, migrasi-migrasi yang diterapkannya dicatat sebagai satu **batch**, dengan nomor mulai dari 1. `status` menampilkan batch setiap migrasi.

| Laravel | LunarPhaseORM | Efek |
|---|---|---|
| `migrate --step` | `migrate --step` | setiap migrasi yang pending menjadi batch-nya sendiri |
| `migrate:rollback` | `rollback` | membatalkan batch terakhir, mulai dari migrasi terbaru |
| `migrate:rollback --step=2` | `rollback --step 2` | membatalkan 2 migrasi terakhir, apa pun batch-nya |
| `migrate:rollback --batch=3` | `rollback --batch 3` | membatalkan batch 3 |
| `migrate:reset` | `reset` | membatalkan semua migrasi |
| `migrate:refresh` | `refresh` | `reset`, lalu `migrate` |
| `migrate:refresh --step=1` | `refresh --step 1` | membatalkan migrasi terakhir, lalu `migrate` |
| `migrate:fresh` | `fresh` | menghapus semua tabel, lalu `migrate` |

- Setiap migrasi dibatalkan di transaksinya sendiri, bersama baris catatannya (MySQL meng-commit DDL secara implisit, jadi di sana hal ini tidak bisa dijamin sepenuhnya). Sebelum ada yang dibatalkan, semua file yang terlibat diperiksa dulu: kalau ada satu yang hilang, tidak ada yang di-rollback.
- `fresh` menghapus **semua tabel di database** (di PostgreSQL: schema yang sedang dipakai), bukan hanya tabel yang dibuat oleh migrasi. Foreign key dinonaktifkan selama penghapusan: `PRAGMA foreign_keys` di SQLite, `FOREIGN_KEY_CHECKS` di MySQL, `CASCADE` di PostgreSQL. View tidak dihapus, kecuali di PostgreSQL, tempat `CASCADE` ikut menghapus view yang dibangun di atas tabel yang dihapus.
- `fresh` memintamu mengetik `yes`. Tanpa terminal (CI, script), perintah ini menolak berjalan kecuali kamu memberi `--force`.
- `rollback`, `reset`, `refresh`, dan `fresh` menghapus data. Pakai saat development; di production, perbaiki kesalahan dengan migrasi baru.
- Tabel pencatat yang dibuat oleh versi lama otomatis mendapat kolom `batch`. Setiap migrasi yang tercatat sebelum itu dihitung sebagai batch tersendiri, jadi `rollback` tetap membatalkannya satu per satu.

### Dari Python {#from-python}

```python
from lunarphase import MigrationRunner

runner = MigrationRunner("migrations")
await runner.migrate()
```

`MigrationRunner(dir)` punya `migrate(step=...)`, `rollback(step=..., batch=...)`, `reset()`, `refresh(step=...)`, `fresh()`, dan `drop_all_tables()`. Masing-masing mengembalikan nama-nama yang diterapkan, dibatalkan, atau dihapusnya. Test memakai `fresh()` supaya setiap test dimulai dari tabel kosong ([bab 9](tutorial/09-testing.md#testsconftestpy-database-untuk-test)).

---

## Foreign key di migrasi {#foreign-keys-in-migrations}

`make:migration` membuat constraint `FOREIGN KEY ... ON DELETE ...` untuk setiap [`ForeignKeyField`](models-and-fields.md#foreign-keys-foreignkeyfield):

| Perubahan | SQLite | PostgreSQL / MySQL |
|---|---|---|
| Tabel baru | `REFERENCES ...` di definisi kolom | `ALTER TABLE ... ADD CONSTRAINT fk_<table>_<column> ...` setelah semua tabel dibuat |
| Kolom `ForeignKeyField` baru | `ADD COLUMN ... REFERENCES ...` | `ADD COLUMN`, lalu `ADD CONSTRAINT` |
| `on_delete` atau tabel tujuannya berubah | tabelnya [dibangun ulang](#sqlite-table-rebuilds) | `DROP` constraint lama, `ADD` yang baru |
| Kolom tidak lagi berupa `ForeignKeyField` | tabelnya dibangun ulang | `DROP CONSTRAINT` (`DROP FOREIGN KEY` di MySQL) |
| Kolom dihapus | dihapus bersama constraint-nya | constraint dihapus dulu, lalu kolomnya |

- Model boleh diberikan dengan urutan apa pun, dan boleh saling menunjuk secara melingkar. Tabel yang ditunjuk dibuat lebih dulu, dan downgrade menghapus constraint sebelum menghapus tabelnya.
- Menjalankan `make:migration` lagi setelah `migrate` tidak menemukan perubahan: constraint yang sudah ada dibaca dari database (`PRAGMA foreign_key_list`, `pg_constraint`, `information_schema`).
- **SQLite** tidak punya `ALTER` untuk constraint, jadi mengubah atau menghapus constraint pada kolom yang sudah ada akan [membangun ulang tabelnya](#sqlite-table-rebuilds).
- Nama constraint-nya `fk_<table>_<column>`, dipendekkan dengan hash kalau lebih dari 60 karakter.

---

## Index di migrasi {#indexes-in-migrations}

`make:migration` membuat [index](models-and-fields.md#indexes-and-unique-columns) yang dideklarasikan sebuah model (`unique=True`, `index=True`, `__indexes__`) dan menjaganya tetap sesuai:

| Perubahan model | Migrasi |
|---|---|
| index baru (juga di tabel yang sudah ada) | `CREATE [UNIQUE] INDEX` setelah kolom dan foreign key |
| index dihapus | `DROP INDEX` sebelum kolom dihapus (SQLite tidak bisa menghapus kolom yang punya index) |
| `index=True` → `unique=True`, atau kolomnya berbeda | hapus, lalu buat lagi |

- Index yang sudah ada dibaca kembali dari database (`PRAGMA index_list`, `pg_index`, `information_schema.STATISTICS`), jadi menjalankan `make:migration` lagi tidak menemukan apa pun untuk dikerjakan.
- Hanya index bernama `ix_...` / `uq_...` atau yang namanya disebut di model yang dikelola. Index lain tidak pernah dihapus.
- Downgrade memulihkan index yang dihapus dan menghapus index yang dibuat.
- Membuat index `UNIQUE` akan gagal kalau tabelnya sudah berisi duplikat. Bersihkan dulu duplikatnya.

---

## Kolom yang berubah {#changed-columns}

`make:migration` membandingkan setiap kolom dengan model: tipenya, apakah nullable, dan default-nya. Kolom yang berbeda akan diubah:

| Database | Perintah |
|---|---|
| PostgreSQL | `ALTER TABLE t ALTER COLUMN c TYPE ... USING c::...`, `SET` / `DROP NOT NULL`, `SET` / `DROP DEFAULT` |
| MySQL | `ALTER TABLE t MODIFY COLUMN c <full definition>` |
| SQLite | tabelnya [dibangun ulang](#sqlite-table-rebuilds) |

```python
class Item(Model):
    name = StringField(nullable=False)   # was StringField()            -> SET NOT NULL
    qty = IntegerField(default=5)        # was IntegerField(default=0)  -> SET DEFAULT 5
    price = IntegerField()               # was FloatField()             -> TYPE INTEGER
```

- Tipe dibandingkan per database dalam bentuk yang sudah dinormalisasi (`int(11)` = `INTEGER`, `character varying(255)` = `VARCHAR(255)`, dan di SQLite hanya [type affinity](https://www.sqlite.org/datatype3.html#type_affinity)-nya), jadi kolom yang dibuat oleh migrasi, atau dibuat sendiri dengan tipe yang setara, tidak pernah dilaporkan berubah.
- Default yang berupa ekspresi SQL, seperti `CURRENT_TIMESTAMP` atau `nextval(...)`, dibiarkan apa adanya. Default berupa callable dan JSON diisi oleh Python saat insert, jadi keduanya tidak punya default di database.
- Primary key tidak diubah.
- Downgrade memulihkan tipe, status nullable, dan default sebelumnya.
- Perubahan tipe mengonversi nilai yang sudah tersimpan, dan akan gagal kalau nilainya tidak cocok (misalnya teks yang bukan angka).

### Menambahkan kolom NOT NULL ke tabel yang sudah berisi baris {#adding-a-not-null-column-to-a-table-with-rows}

Kolom `NOT NULL` tanpa default tidak bisa ditambahkan ke tabel yang sudah punya baris, jadi kolom itu ditambahkan sebagai nullable dulu. `make:migration` berikutnya baru menjadikannya `NOT NULL`:

1. `make:migration` + `migrate`: kolomnya sudah ada, dan baris-baris lama berisi `NULL`.
2. Isi nilainya (dengan migrasi data atau `UPDATE`).
3. `make:migration` + `migrate`: `SET NOT NULL`. Selama masih ada `NULL`, migrasi ini gagal tanpa mengubah apa pun.

Memberi field itu `default=` menghindari langkah kedua.

### Membangun ulang tabel di SQLite {#sqlite-table-rebuilds}

SQLite hanya bisa menambah atau menghapus kolom, jadi perubahan lain (tipe, status nullable, atau default yang berubah, atau foreign key yang berubah) membangun ulang tabelnya, mengikuti [prosedur dari SQLite](https://www.sqlite.org/lang_altertable.html#otheralter):

1. buat tabel baru dengan kolom-kolom dari model;
2. salin baris-barisnya;
3. hapus tabel lama dan ganti nama tabel baru;
4. buat ulang index-nya, baik milik model maupun yang dibuat sendiri.

- Kalau foreign key aktif, menghapus tabel lama akan memicu aksi `ON DELETE` di tabel-tabel yang menunjuk ke sana, sehingga `CASCADE` akan menghapus baris-baris mereka. Migrasi yang membangun ulang tabel mencantumkan tabel-tabel itu di `SQLITE_REBUILT_TABLES`. `lunarphase migrate` dan `rollback` lalu mematikan foreign key sebelum transaksi dimulai (SQLite mengabaikan pengaturan ini di dalam transaksi) dan menyalakannya lagi sesudahnya.
- Sebelum commit, `PRAGMA foreign_key_check` memeriksa tabel-tabel yang dibangun ulang. Baris yang menunjuk ke induk yang tidak ada (misalnya setelah menambahkan foreign key) membuat migrasinya gagal, dan tidak ada yang berubah.
- Downgrade membangun ulang tabelnya lagi dari perintah `CREATE TABLE` aslinya.
- Tabel yang dipakai oleh trigger atau view tidak dibangun ulang. Sebuah `MigrationWarning` memberi tahu apa saja yang dilewati.
- `MigrationDiff.generate_diff()` membungkus perintah-perintah seperti itu dengan `PRAGMA foreign_keys = OFF / ON`. Cara itu hanya berhasil kalau perintahnya dijalankan satu per satu di luar transaksi, jadi lebih baik pakai `lunarphase migrate`.

---

## Seeder dan factory {#seeders-and-factories}

**Factory** membuat object model berisi data demo atau data test; **seeder** mengisi database dengan object-object itu, seperti di Laravel.

### Factory {#factories}

Buat subclass `Factory` untuk sebuah model, lalu kembalikan nilai-nilai field dari `definition()`. `n` menghitung 1, 2, 3, ... untuk setiap model, sehingga nilai yang harus unik tetap unik:

```python
from lunarphase import Factory

class AuthorFactory(Factory[Author]):
    model = Author

    def definition(self, n: int) -> dict:
        return {"name": f"Author {n}", "email": f"author{n}@example.com"}

class PostFactory(Factory[Post]):
    model = Post

    def definition(self, n: int) -> dict:
        return {"title": f"Post {n}", "author_id": AuthorFactory}  # creates an author

author = await AuthorFactory.create()                 # saved
author = await AuthorFactory.create(name="Ada")       # arguments override the definition
posts = await PostFactory.create_many(10)             # 10 posts with 10 new authors, one transaction
posts = await PostFactory.create_many(3, author_id=author.id)  # all by Ada
draft = AuthorFactory.make()                          # not saved; make_many(n) for several
```

- Nilai definisi yang berupa factory lain (class atau instance) membuat `create()` membuat baris itu dulu, lalu menyimpan primary key-nya. `make()` tidak menyimpan apa pun, jadi field seperti itu harus kamu berikan sendiri kepadanya.
- `create()` memakai `Model.create()`, jadi hook model ikut berjalan. `create_many()` menyimpan semuanya dalam satu transaksi.
- Varian ("state") adalah subclass: `class AdminFactory(AuthorFactory)` yang `definition()`-nya mengembalikan `{**super().definition(n), "role": "admin"}`. Factory-factory untuk model yang sama berbagi nomor urut model itu.
- `AuthorFactory.reset_sequence()` memulai nomornya lagi dari 1, misalnya di antara test.
- Untuk data yang terlihat nyata, pakai library seperti [Faker](https://faker.readthedocs.io/) di dalam `definition()` (`pip install faker`).

### Seeder {#seeders}

```bash
lunarphase make:seeder DatabaseSeeder   # seeders/database_seeder.py: the seeder db:seed runs
lunarphase make:seeder UserSeeder       # seeders/user_seeder.py
```

```python
# seeders/user_seeder.py
from lunarphase import Seeder
from myapp.factories import AuthorFactory, PostFactory

class UserSeeder(Seeder):
    async def run(self) -> None:
        ada = await AuthorFactory.create(name="Ada")
        await PostFactory.create_many(5, author_id=ada.id)

# seeders/database_seeder.py
from lunarphase import Seeder

class DatabaseSeeder(Seeder):
    async def run(self) -> None:
        await self.call("UserSeeder", "TagSeeder")  # in this order; classes work too
```

```bash
lunarphase db:seed                       # runs DatabaseSeeder
lunarphase db:seed --class UserSeeder    # runs one seeder
lunarphase fresh --force --seed          # drop every table, migrate, seed
```

- `db:seed` meng-import setiap file di folder seeder dan mencari seeder berdasarkan nama class-nya. Folder induknya dan direktori saat ini dimasukkan ke `sys.path`, jadi seeder bisa meng-import model-modelmu seperti biasa.
- **Seeding berjalan dalam satu transaksi:** kalau sebuah seeder melempar exception, semua yang sudah ditulis selama proses itu di-rollback, dan perintahnya keluar dengan status `1`.
- Setiap seeder mencetak `Seeding: Name` dan `Seeded: Name (12 ms)`.
- Di dalam kode (misalnya di test), jalankan seeder dengan `await UserSeeder().run()`.
