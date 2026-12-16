# 6. Mengubah model

!!! abstract "Di bab ini"

    - Menambahkan kolom ke tabel yang sudah berisi data
    - Menambahkan tabel baru, termasuk tabel penghubung untuk relasi many-to-many
    - Membuat, memeriksa, menjalankan, dan membatalkan migrasi
    - Menghubungkan postingan dengan tag, dan menaikkan penghitung dengan aman

---

## Apa yang kita tambahkan

Blog mendapat dua fitur baru:

- **Penghitung kunjungan.** Setiap postingan mendapat kolom baru, `views`.
- **Tag.** Sebuah postingan bisa punya beberapa tag, dan sebuah tag bisa ada di beberapa postingan. Ini adalah relasi **many-to-many**.

Relasi many-to-many butuh tabel ketiga, yaitu **tabel penghubung** (disebut juga *pivot table*). Setiap barisnya menghubungkan satu postingan dengan satu tag:

```text
posts                          post_tags             tags
id  title                      post_id  tag_id       id  name
3   The First Computer Bug     3        1            1   history
4   Why COBOL Reads Like ...   3        2            2   hardware
                               4        1            3   languages
                               4        3
```

Postingan 3 punya tag 1 dan 2; postingan 4 punya tag 1 dan 3; tag 1 ada di kedua postingan.

## Perbarui modelnya

Ubah `models.py` menjadi seperti ini; baris yang ditandai adalah yang baru:

```python title="models.py" hl_lines="3 7 8 24 27 30-39"
--8<-- "docs_src/tutorial/models/06.py"
```

`views = IntegerField(nullable=False, default=0)`
:   Bilangan bulat yang wajib diisi. Postingan yang sudah ada belum punya nilai untuk kolom ini; `default=0` memberi mereka `0`.

`class Tag(Model)`
:   Tabel baru, `tags`, dengan nama yang unik.

`class PostTag(Model)`
:   Tabel penghubung. Tanpa `__tablename__`, namanya akan menjadi `posttags`; `post_tags` lebih mudah dibaca.

    - Dua foreign key menunjuk ke sebuah postingan dan sebuah tag. `on_delete="CASCADE"` menghapus hubungan milik postingan atau tag yang dihapus (tag-nya sendiri tetap ada).
    - `Index("post_id", "tag_id", unique=True)` membuat setiap pasangan postingan dan tag unik, jadi sebuah postingan tidak bisa mendapat tag yang sama dua kali.

`tags = BelongsToMany(lambda: Tag, through=lambda: PostTag)`
:   "Sebuah postingan **dimiliki oleh banyak** tag, lewat `PostTag`." Class `Tag` punya relasi kebalikannya, `posts`.

## Buat migrasinya

```bash
lunarphase make:migration add_tags_and_views
```

```text title="Output"
--8<-- "docs_src/tutorial/output/make-migration-tags.txt"
```

LunarPhaseORM membandingkan model dengan database dan menemukan tiga perubahan. Baca file-nya sebelum dijalankan:

```python title="migrations/1796200670_add_tags_and_views.py"
--8<-- "docs_src/tutorial/output/migration-tags-file.py.txt"
```

- `ALTER TABLE posts ADD COLUMN views ... DEFAULT 0` menambahkan kolomnya; setiap postingan yang sudah ada mendapat `0`.
- Dua perintah `CREATE TABLE` dan dua unique index membuat `tags` dan `post_tags`.
- `downgrade()` melakukan kebalikannya, dengan urutan terbalik: hapus `post_tags`, hapus `tags`, hapus kolom `views`.

!!! note "Kolom wajib tanpa default"

    Seandainya kamu menulis `IntegerField(nullable=False)` tanpa `default=`, postingan yang sudah ada tidak punya nilai untuk diisikan. LunarPhaseORM lalu menambahkan kolomnya sebagai nullable dulu; kamu mengisi nilainya, dan migrasi berikutnya menjadikannya wajib. Memberi `default=` menghindari langkah tambahan itu. Lihat [Kolom wajib di tabel yang sudah berisi data](../migrations-cli.md#adding-a-not-null-column-to-a-table-with-rows).

## Jalankan

```bash
lunarphase migrate
```

```text title="Output"
--8<-- "docs_src/tutorial/output/migrate-tags.txt"
```

```bash
lunarphase status
```

```text title="Output"
--8<-- "docs_src/tutorial/output/status-tags.txt"
```

Migrasi baru ini berjalan di **batch 2**: `migrate` kali ini adalah yang kedua.

## Batalkan dengan `rollback`

Misalkan kamu menyadari ada kesalahan tepat setelah migrate. `rollback` menjalankan `downgrade()` untuk setiap migrasi di batch terakhir:

```bash
lunarphase rollback
```

```text title="Output"
--8<-- "docs_src/tutorial/output/rollback.txt"
```

```bash
lunarphase status
```

```text title="Output"
--8<-- "docs_src/tutorial/output/status-rolled-back.txt"
```

Migrasinya kembali berstatus pending: kolom `views` dan kedua tabel sudah hilang. Untuk memperbaiki kesalahan, kamu sekarang mengubah model, menghapus file migrasinya, lalu membuat yang baru. Di sini tidak ada yang salah, jadi terapkan lagi:

```bash
lunarphase migrate
```

!!! warning "Rollback menghapus data"

    `downgrade()` menghapus tabel dan kolom beserta datanya. Di database aplikasi sungguhan, lebih baik buat migrasi baru yang memperbaiki masalahnya ke depan.

## Tag dalam aksi

Program di bab ini adalah `tags.py`. Mulai dari database kosong:

```bash
lunarphase fresh --force
```

```text title="Output"
--8<-- "docs_src/tutorial/output/fresh-tags.txt"
```

`fresh` menghapus semua tabel dan menjalankan **semua** migrasi lagi, jadi keduanya berjalan, sebagai satu batch.

### Kolom baru

```python
--8<-- "docs_src/tutorial/blog/tags.py:views"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt:1:1"
```

Data contoh tidak menyebut `views`, jadi setiap postingan mendapat nilai default-nya, `0`.

### Hubungkan tag dengan postingan

```python
--8<-- "docs_src/tutorial/blog/tags.py:attach"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt:2:2"
```

- `await post.tags.attach(tag, ...)` menambahkan baris ke `post_tags`, satu per tag.
- `await post.tags` (tanpa method) membaca tag-tagnya, seperti relasi lainnya.

### Arah sebaliknya

```python
--8<-- "docs_src/tutorial/blog/tags.py:other_side"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt:3:3"
```

`Tag.posts` membaca tabel penghubung yang sama dari sisi tag.

### Mengubah hubungan

```python
--8<-- "docs_src/tutorial/blog/tags.py:sync"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt:4:7"
```

| Method | Fungsinya | Hasilnya |
|---|---|---|
| `attach(a, b, ...)` | menambahkan hubungan; tag yang sudah terhubung dilewati | jumlah hubungan yang ditambahkan |
| `detach(a, ...)` | menghapus hubungan itu; `detach()` tanpa argumen menghapus semuanya | jumlah hubungan yang dihapus |
| `sync([a, b])` | membuat postingan punya **tepat** tag-tag ini | id yang ditambahkan dan dilepas |

Hasil `sync()` memakai id tag: `history` adalah 1, `hardware` 2, `languages` 3. Tag dan postingan itu sendiri tidak pernah dihapus oleh method-method ini; hanya hubungannya.

### Menambah 1 ke penghitung

```python
--8<-- "docs_src/tutorial/blog/tags.py:update"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt:8:9"
```

`Post.where(...).update(views=Post.views + 1)` mengirim satu perintah, `UPDATE posts SET views = views + 1 WHERE ...`. Database sendiri yang melakukan penjumlahannya.

Kenapa tidak `bug.views += 1` lalu `await bug.save()`? Kalau dua pengunjung membuka postingan itu di saat yang sama, kedua program membaca `5`, keduanya menulis `6`, dan satu kunjungan hilang. Dengan `Post.views + 1`, database menambahkan 1 dua kali: `7`.

`update()` mengubah database, bukan object yang sudah ada di programmu: `bug` tetap menunjukkan `0` sampai kamu memuatnya lagi.

## Program lengkapnya

??? example "tags.py"

    ```python title="tags.py"
    --8<-- "docs_src/tutorial/blog/tags.py"
    ```

```bash
lunarphase fresh --force
python tags.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt"
```

## Kesalahan umum

??? failure "Aku mengedit migrasi yang sudah dijalankan, dan tidak terjadi apa-apa"

    `migrate` hanya menjalankan file yang belum dicatatnya. Rollback dulu (`lunarphase rollback`), edit, lalu migrate lagi; atau, lebih baik, buat migrasi baru untuk perubahan itu.

??? failure "`OperationalError: near "DROP": syntax error` saat `lunarphase rollback`"

    Membatalkan migrasi ini menghapus kolom `views`, dan SQLite baru bisa menghapus kolom mulai versi 3.35 (2021). Python-mu membawa SQLite yang lebih lama; cek dengan:

    ```bash
    python -c "import sqlite3; print(sqlite3.sqlite_version)"
    ```

    Rollback yang gagal tidak mengubah apa pun. Instal Python yang lebih baru, atau lewati langkah rollback: bagian tutorial selanjutnya tidak membutuhkannya.

??? failure "`sqlite3.IntegrityError: UNIQUE constraint failed: tags.name`"

    Tag dengan nama itu sudah ada. Muat dengan `await Tag.where(name="history").first()`, jangan dibuat lagi.

??? failure "`attach()` tidak melakukan apa-apa, dan muncul `RuntimeWarning` tentang `never awaited`"

    `post.tags.attach(tag)` butuh `await`, seperti setiap pemanggilan database.

??? failure "`sqlite3.OperationalError: table posts has no column named views`"

    Model sudah punya field baru, tapi database belum punya kolomnya: migrasinya belum dibuat atau belum dijalankan. Jalankan `lunarphase make:migration ...` dan `lunarphase migrate`. (Membaca atau mengurutkan berdasarkan kolom itu memberi error serupa, `no such column`.)

## Terbiasa dengan framework lain?

??? tip "Terbiasa dengan Laravel?"

    - Kamu tidak pernah menulis `$table->integer('views')->default(0)`: kamu menambahkan field ke model, dan `make:migration` menuliskan `ALTER TABLE`-nya.
    - `belongsToMany(Tag::class)` menjadi `BelongsToMany(lambda: Tag, through=lambda: PostTag)`. Kamu menamai tabel penghubungnya sendiri, bukan mengandalkan konvensi `post_tag`.
    - `attach()`, `detach()`, dan `sync()` namanya sama: `$post->tags()->attach($id)` menjadi `await post.tags.attach(tag)`.
    - `Post::where(...)->increment('views')` menjadi `await Post.where(...).update(views=Post.views + 1)`.

??? tip "Terbiasa dengan Django atau SQLAlchemy?"

    - **Django:** `ManyToManyField` membuatkan tabel penghubung untukmu; di sini kamu mendeklarasikannya, seperti `through=` di Django. `post.tags.add()`, `remove()`, dan `set()` menjadi `attach()`, `detach()`, dan `sync()`. `F("views") + 1` menjadi `Post.views + 1`.
    - **SQLAlchemy:** tabel penghubung adalah `secondary=` dari sebuah `relationship()`. Daripada `post.tags.append(tag)` lalu commit, panggil `await post.tags.attach(tag)`, yang langsung menulis. Migrasinya mirip autogenerate di Alembic, termasuk `downgrade()`-nya.

---

**Ringkasan:** kamu menambahkan sebuah kolom dan dua tabel dengan mengubah model, membaca dan menjalankan migrasi yang dibuat, membatalkannya dengan `rollback` lalu menerapkannya lagi, menghubungkan postingan dan tag dengan `attach()`, `detach()`, dan `sync()`, serta menaikkan penghitung dengan aman di dalam database.

**Berikutnya:** [7. Transaksi](07-transactions.md), tempat beberapa perubahan berhasil atau gagal bersama-sama.
