# 2. Model dan migrasi

!!! abstract "Di bab ini"

    - Apa itu model
    - Menggambarkan dua tabel blog, penulis dan postingan, sebagai class Python
    - Apa itu migrasi
    - Membuat tabel-tabelnya dengan perintah `lunarphase`

---

## Apa itu model?

Database menyimpan data dalam **tabel**. Tabel mirip spreadsheet: setiap **kolom** punya nama dan jenis nilai, dan setiap **baris** adalah satu data. Tabel penulis blog bisa terlihat seperti ini:

| id | name | email |
|---|---|---|
| 1 | Ada Lovelace | ada@example.com |
| 2 | Grace Hopper | grace@example.com |

**Model** adalah class Python yang menggambarkan satu tabel. Setiap bagian tabel punya pasangannya di Python:

| Di database | Di Python |
|---|---|
| tabel `authors` | class `Author` |
| kolom `name` | atribut `name = StringField()` |
| satu baris | satu object, misalnya `Author(name="Ada Lovelace", ...)` |

## Tulis modelnya

Buat `models.py` di folder `blog`:

```python title="models.py"
--8<-- "docs_src/tutorial/models/02.py"
```

Berikut arti setiap bagiannya.

`class Author(Model):`
:   Mewarisi `Model` menjadikan sebuah class sebagai model. Nama tabelnya adalah nama class dalam huruf kecil, ditambah huruf `s`: `Author` menjadi `authors`, `Post` menjadi `posts`. Untuk memakai nama lain, tambahkan `__tablename__ = "writers"` ke dalam class. Lakukan itu setiap kali nama otomatisnya terasa janggal: `Category` akan menjadi `categorys`, dan `BlogPost` menjadi `blogposts`.

`id`, yang tidak kamu tulis
:   Setiap model otomatis mendapat kolom `id`. Kolom ini adalah **primary key**: nomor yang diberikan database ke setiap baris baru (1, 2, 3, ...) dan tidak pernah dipakai ulang, sehingga setiap baris bisa ditemukan lewat nomor itu.

`name = StringField(nullable=False)`
:   Kolom teks (sampai 255 karakter). `nullable=False` membuatnya wajib diisi: baris tanpa nama akan ditolak. Di database, nilai yang kosong disebut `NULL`, dari situlah nama *nullable* berasal.

`email = StringField(nullable=False, unique=True)`
:   `unique=True` berarti tidak boleh ada dua penulis dengan email yang sama. Database yang memeriksanya untukmu.

`published = BooleanField(default=False)`
:   Kolom benar/salah. `default=False` dipakai ketika kamu membuat postingan tanpa menyebutkan apakah postingan itu sudah terbit.

`author_id = ForeignKeyField(Author, on_delete="CASCADE", nullable=False)`
:   Menghubungkan setiap postingan dengan penulisnya, dengan menyimpan `id` si penulis. Ini disebut **foreign key**.

    - Database menolak `author_id` yang bukan milik penulis yang ada.
    - `on_delete="CASCADE"`: ketika seorang penulis dihapus, postingan-postingannya ikut terhapus.

Jenis field yang dipakai di tutorial ini:

| Field | Nilai Python | Contoh |
|---|---|---|
| `StringField` | `str` | `"Ada Lovelace"` |
| `IntegerField` | `int` | `42` |
| `FloatField` | `float` | `9.5` |
| `BooleanField` | `bool` | `True` |
| `DateTimeField` | `datetime` | `datetime(2026, 12, 2, 9, 30)` |
| `JSONField` | `dict`, `list`, ... | `{"tags": ["python"]}` |
| `ForeignKeyField` | `id` dari baris lain | `1` |

Semua opsinya ada di [Models and fields](../models-and-fields.md).

## Apa itu migrasi?

Model-modelmu menggambarkan tabel yang kamu **inginkan**. Database belum tahu apa-apa tentangnya: `blog.db` masih kosong.

**Migrasi** adalah file Python kecil berisi SQL yang mengubah struktur database. Isinya dua bagian:

- `upgrade()` menerapkan perubahan, misalnya membuat tabel;
- `downgrade()` membatalkannya.

File migrasi disimpan di proyekmu, berdampingan dengan kodemu. Setiap salinan aplikasi (milikmu, milik rekan setim, server production) menjalankan file yang sama dengan urutan yang sama, sehingga semuanya punya tabel yang sama. Anggap saja migrasi sebagai commit untuk struktur database-mu.

Kamu tidak perlu menulis migrasi sendiri. LunarPhaseORM membandingkan model-modelmu dengan database, lalu menuliskan migrasinya untukmu.

## Beri tahu perintah `lunarphase` di mana semuanya berada

Saat menginstal LunarPhaseORM, perintah `lunarphase` ikut terpasang. Perintah ini butuh dua pengaturan:

- **URL database**: sama dengan yang kamu pakai di `hello.py`;
- **module yang berisi model-modelmu**: `models`, untuk file `models.py`.

Atur sekali di terminalmu:

=== "macOS / Linux"

    ```bash
    export LUNARPHASE_DATABASE_URL=sqlite:///blog.db
    export LUNARPHASE_MODELS=models
    ```

=== "Windows (PowerShell)"

    ```powershell
    $env:LUNARPHASE_DATABASE_URL = "sqlite:///blog.db"
    $env:LUNARPHASE_MODELS = "models"
    ```

Pengaturan ini berlaku sampai terminalnya ditutup. Di terminal baru, atur lagi, atau tambahkan ke setiap perintah: `--database-url sqlite:///blog.db --models models`.

## Cek statusnya

```bash
lunarphase status
```

```text title="Output"
--8<-- "docs_src/tutorial/output/status-empty.txt"
```

Belum ada migrasi sama sekali.

## Buat migrasinya

```bash
lunarphase make:migration create_blog_tables
```

```text title="Output"
--8<-- "docs_src/tutorial/output/make-migration.txt"
```

- `create_blog_tables` adalah nama pilihanmu; gambarkan perubahannya.
- Angka di depannya adalah waktu file itu dibuat, supaya migrasi selalu dijalankan sesuai urutan pembuatannya. Angkamu pasti berbeda.

Buka file baru di folder `migrations`:

```python title="migrations/1796199783_create_blog_tables.py"
--8<-- "docs_src/tutorial/output/migration-file.py.txt"
```

- `upgrade()` membuat kedua tabel dan index yang menjaga email tetap unik.
- `downgrade()` menghapus tabel-tabelnya lagi, dengan urutan terbalik: postingan dulu, karena postingan menunjuk ke penulis.
- `SQLITE_REBUILT_TABLES` dipakai ketika perubahan berikutnya memaksa SQLite membangun ulang sebuah tabel. Kamu bisa mengabaikannya.

!!! warning "Selalu baca migrasi sebelum menjalankannya"

    Ketika kamu menghapus sebuah field dari model, migrasi yang dibuat akan menghapus kolom itu, beserta datanya.

## Jalankan migrasinya

```bash
lunarphase migrate
```

```text title="Output"
--8<-- "docs_src/tutorial/output/migrate.txt"
```

Cek lagi:

```bash
lunarphase status
```

```text title="Output"
--8<-- "docs_src/tutorial/output/status-applied.txt"
```

`[X]` menandai migrasi yang sudah dijalankan. **Batch** adalah semua yang diterapkan oleh satu kali `lunarphase migrate`; `lunarphase rollback` membatalkan batch terakhir.

Sekarang proyekmu terlihat seperti ini:

```text
blog/
├── .venv/
├── blog.db                  database-nya
├── hello.py
├── migrations/
│   └── 1796199783_create_blog_tables.py
└── models.py
```

!!! info "LunarPhaseORM mencatat apa saja yang sudah dijalankan"

    `migrate` mencatat setiap migrasi di tabelnya sendiri, `_lunarphase_migrations`, dan hanya menjalankan file yang belum tercatat. Menjalankan `lunarphase migrate` sekali lagi tidak melakukan apa-apa sampai kamu menambahkan migrasi baru.

## Kesalahan umum

??? failure "`error: ModuleNotFoundError: No module named 'models'`"

    Perintahnya tidak bisa meng-import model-modelmu. Mungkin kamu menjalankannya di folder lain (`cd` ke folder `blog`, tempat `models.py` berada), atau `LUNARPHASE_MODELS` berisi nama module yang lain.

??? failure "`sqlite3.OperationalError: no such table: authors`"

    Sebuah program memakai tabel yang belum ada. Jalankan `lunarphase migrate` dulu, dan pastikan program serta perintahnya memakai URL database yang sama (`sqlite:///blog.db`).

??? failure "Aku mengubah model, tapi tabelnya tidak berubah"

    Perubahan model tidak diterapkan otomatis. Setelah mengubah model, jalankan `lunarphase make:migration` dengan nama baru, baca file-nya, lalu jalankan `lunarphase migrate`. Jangan mengedit migrasi yang sudah dijalankan; buat migrasi baru.

## Terbiasa dengan framework lain?

??? tip "Terbiasa dengan Laravel?"

    - Di Laravel kamu menulis setiap migrasi sendiri dengan `Schema` builder. Di sini migrasi dibuat dari model, jadi model menjadi satu-satunya tempat kolom dideklarasikan.
    - Nama perintahnya sama dengan Artisan: `migrate`, `rollback`, `reset`, `refresh`, `fresh`, dan `migrate:status`. `migrate:rollback`, `migrate:fresh`, dan nama `migrate:` lainnya juga bisa dipakai sebagai alias.
    - Nama tabelnya lebih sederhana daripada di Eloquent: nama class dalam huruf kecil ditambah `s` (`BlogPost` menjadi `blogposts`, `Category` menjadi `categorys`), bukan `blog_posts` dan `categories`. Isi `__tablename__` untuk mendapat nama seperti di Eloquent.

??? tip "Terbiasa dengan Django atau SQLAlchemy?"

    - **Django:** `make:migration` adalah `makemigrations`, dan `migrate` adalah `migrate`. File yang dibuat berisi SQL, bukan operations, jadi kamu bisa melihat persis apa yang akan dijalankan.
    - **SQLAlchemy:** ini seperti `--autogenerate` di Alembic, tapi sudah terpasang. Class model sekaligus menjadi definisi tabel; tidak ada object `Table` atau `metadata` terpisah.

---

**Ringkasan:** kamu menggambarkan dua tabel sebagai model, membuat migrasi dari model-model itu, lalu menjalankannya. Sekarang `blog.db` punya tabel `authors` dan `posts` yang masih kosong.

**Berikutnya:** [3. Membuat, membaca, mengubah, menghapus](03-crud.md), tempat kamu mengisinya.
