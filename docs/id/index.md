# LunarPhaseORM

**LunarPhaseORM membuat program Python kamu bisa menyimpan dan mencari data di SQLite, PostgreSQL, dan MySQL lewat class dan object Python, tanpa menulis SQL sendiri.**

LunarPhaseORM bersifat *async*: setiap pemanggilan ke database ditulis dengan `await`, sehingga cocok dengan framework web Python modern seperti FastAPI, Litestar, dan Sanic.

!!! question "Apa itu ORM?"

    Database menyimpan data dalam **tabel** yang terdiri dari baris dan kolom, dan biasanya kita berbicara dengannya memakai **SQL**, sebuah bahasa tersendiri. **ORM** (Object-Relational Mapper) menjadi penerjemahnya: tabel menjadi **class** Python, baris menjadi **object**, dan membaca atau menyimpan object berubah menjadi perintah SQL yang tepat.

---

## Sekilas

Gambarkan tabel-tabelmu sebagai class:

```python title="models.py"
--8<-- "docs_src/tutorial/models/02.py"
```

Lalu olah datanya dengan Python:

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:and"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:3:3"
```

LunarPhaseORM mengubah baris-baris ini menjadi dua perintah `SELECT`, lalu mengubah hasilnya kembali menjadi object `Author` dan `Post`. [Tutorial](tutorial/index.md) membangun contoh ini dari folder kosong.

---

## Kenapa LunarPhaseORM?

- **Mudah dibaca.** `await Author.create(...)`, `await post.save()`, `Post.where(Post.published == True)`. Kalau kamu pernah memakai Eloquent di Laravel atau ORM Django, kamu akan langsung merasa familiar.
- **Tidak ada query "N+1" yang tidak disengaja.** Mengulang daftar penulis lalu membaca postingan setiap penulis hanya menjalankan *satu* query tambahan, bukan satu per penulis. ([Bagaimana caranya?](relations-and-batching.md))
- **Hasil yang sama di setiap database.** Di bagian di mana SQLite, PostgreSQL, dan MySQL berbeda pendapat (huruf besar-kecil, urutan nilai kosong), ada opsi yang memberi satu jawaban di mana pun. ([Detail](database-differences.md))
- **Migrasi dibuatkan untukmu.** Ubah sebuah model, jalankan `lunarphase make:migration`, dan SQL untuk memperbarui tabel dibuat otomatis. Nama perintahnya (`migrate`, `rollback`, `fresh`, `db:seed`) sama seperti di Laravel.
- **Siap untuk aplikasi web.** Integrasi FastAPI, Litestar, Sanic, dan Starlette memberi setiap request transaksinya sendiri. ([Web frameworks](web-frameworks.md))
- **Diuji dan diukur.** Test suite dijalankan di SQLite, PostgreSQL, dan MySQL, dan benchmark melawan SQLAlchemy serta Tortoise ORM dijalankan di setiap perubahan ([BENCHMARK.md](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/BENCHMARK.md)).

---

## Mulai dari mana?

<div class="grid cards" markdown>

-   :material-school:{ .lg .middle } **Baru mengenal database atau ORM**

    ---

    Ikuti tutorial dari bab pertama. Setiap konsep dijelaskan dengan bahasa sederhana, dan setiap langkah menampilkan output aslinya.

    [:octicons-arrow-right-24: Mulai tutorial](tutorial/index.md)

-   :material-language-php:{ .lg .middle } **Terbiasa dengan Laravel**

    ---

    Halaman yang memetakan Eloquent dan Artisan ke LunarPhaseORM, dan kotak *Terbiasa dengan Laravel?* di setiap bab tutorial.

    [:octicons-arrow-right-24: Pindah dari Laravel](coming-from/laravel.md) · [Tutorial](tutorial/index.md)

-   :material-language-python:{ .lg .middle } **Terbiasa dengan Django atau SQLAlchemy**

    ---

    Halaman yang memetakan ORM Django, SQLAlchemy, dan Alembic ke LunarPhaseORM, dan kotak perbandingan di setiap bab tutorial.

    [:octicons-arrow-right-24: Pindah dari Django](coming-from/django.md) · [SQLAlchemy](coming-from/sqlalchemy.md)

-   :material-book-open-variant:{ .lg .middle } **Mencari sesuatu**

    ---

    Semua opsi, method, dan perintah, beserta perilakunya yang tepat di setiap database, ditambah cheat sheet satu halaman.

    [:octicons-arrow-right-24: Cheat sheet](syntax-cheatsheet.md) · [Panduan](getting-started.md) · [FAQ](faq.md)

</div>

---

## Instalasi

```bash
pip install lunarphase-orm                # sudah termasuk SQLite
pip install "lunarphase-orm[postgres]"    # menambah PostgreSQL (asyncpg)
pip install "lunarphase-orm[mysql]"       # menambah MySQL (aiomysql)
```

LunarPhaseORM membutuhkan Python 3.9 atau lebih baru. Dokumentasi ini untuk versi 0.3.0 ke atas; cek versimu dengan `pip show lunarphase-orm`.

---

## Susunan dokumentasi ini

| Bagian | Dipakai untuk | Gaya |
|---|---|---|
| [Tutorial](tutorial/index.md) | belajar, mulai dari baris kode pertama | langkah demi langkah, satu proyek kecil |
| [Panduan](getting-started.md) | memakai sebuah fitur, dengan semua opsinya | lengkap, disusun per topik |
| [Pindah dari](coming-from/laravel.md) | menerjemahkan apa yang kamu tahu dari Laravel, Django, atau SQLAlchemy | tabel berdampingan |
| [Referensi](syntax-cheatsheet.md) | mencari sesuatu dengan cepat, atau memperbaiki error | cheat sheet, FAQ, dan pemecahan masalah |
| [Konsep](concepts/how-it-works.md) | memahami apa yang terjadi di dalamnya | penjelasan dan diagram |

Panduan, halaman "Pindah dari", dan referensi sementara masih dalam bahasa Inggris.

Setiap contoh kode di tutorial dan cheat sheet, beserta output yang ditampilkan di bawahnya, dijalankan oleh test suite proyek ini, jadi keduanya selalu sesuai dengan versi terbaru.

**Butuh bantuan?** Buka issue di [GitHub](https://github.com/LunarPy-Labs/LunarPhaseORM/issues).
