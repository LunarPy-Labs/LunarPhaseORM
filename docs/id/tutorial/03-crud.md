# 3. Membuat, membaca, mengubah, menghapus

!!! abstract "Di bab ini"

    - Menambahkan baris ke sebuah tabel
    - Membacanya kembali, sekaligus atau satu per satu
    - Mengubah sebuah baris dan melihat SQL yang dijalankan
    - Menghapus sebuah baris

Empat operasi ini sering disebut **CRUD**: **C**reate (membuat), **R**ead (membaca), **U**pdate (mengubah), **D**elete (menghapus). Keempatnya mencakup hampir semua yang dilakukan sebuah program terhadap datanya.

---

## Programnya

Buat `crud.py` di folder `blog`. File lengkapnya ada di [akhir bab ini](#program-lengkapnya); bagian-bagian di bawah menjelaskannya sepotong demi sepotong. Setiap potongan ditempatkan di dalam `async with create_engine(...) as engine:`, seperti di bab 1, dan memakai model dari `models.py`:

```python
import asyncio

from lunarphase import create_engine

from models import Author
```

## Membuat

```python
--8<-- "docs_src/tutorial/blog/crud.py:create"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/crud.txt:1:3"
```

Ada dua cara menambahkan baris:

- **`await Author.create(...)`** membuat object dan menyimpannya dalam satu langkah. Hasilnya adalah object yang sudah tersimpan, yang sudah tahu `id` pemberian database.
- **`Author(...)` lalu `await grace.save()`** membuat object-nya dulu. Sebelum disimpan, object itu hanya ada di programmu: `id`-nya `None`, dan database belum punya baris tersebut. `save()` menyisipkannya ke database dan mengisi `id`-nya.

Keduanya mengirim perintah `INSERT` ke database. Kolom-kolomnya kamu berikan sebagai keyword argument: `name=...`, `email=...`.

## Membaca

```python
--8<-- "docs_src/tutorial/blog/crud.py:read"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/crud.txt:4:8"
```

- **`await Author.all()`** mengembalikan semua baris di tabel, sebagai list berisi object `Author`.
- **Mencetak sebuah object** menampilkan class dan `id`-nya, seperti `<Author id=1>`. Untuk melihat datanya, pakai atributnya: `author.name`, `author.email`.
- **`Author.where(kondisi)`** hanya menyisakan baris yang cocok dengan kondisi. **`.first()`** mengembalikan baris pertama di antaranya, atau **`None`** kalau tidak ada yang cocok.

Kondisi `Author.email == "grace@example.com"` terlihat seperti perbandingan biasa, tapi tidak dihitung oleh Python. Karena ditulis dengan **class**-nya (`Author.email`, bukan `author.email`), ia membangun gambaran kondisi yang kemudian diubah LunarPhaseORM menjadi SQL: `WHERE authors.email = ?`. Bab berikutnya menampilkan banyak kondisi lainnya.

!!! warning "Periksa `None`"

    `first()` mengembalikan `None` ketika tidak ada yang cocok. Periksa hasilnya sebelum dipakai:

    ```python
    author = await Author.where(Author.email == email).first()
    if author is None:
        print("No author with that email")
    else:
        print(author.name)
    ```

## Mengubah

```python
--8<-- "docs_src/tutorial/blog/crud.py:update"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/crud.txt:9:11"
```

Untuk mengubah sebuah baris, ubah atribut object-nya, lalu `await obj.save()`.

LunarPhaseORM mengingat nilai setiap object saat dimuat atau terakhir disimpan:

- **`is_dirty`** bernilai `True` kalau ada yang berubah sejak saat itu;
- **`get_dirty_changes()`** menampilkan apa saja yang berubah.

`save()` memakai informasi ini untuk hanya mengirim kolom yang berubah. Untuk memperlihatkannya, program menyalakan **`engine.echo`**, yang mencetak setiap perintah SQL:

```text
[lunarphase.sql] UPDATE authors SET name = ? WHERE id = ?  ('Grace Brewster Hopper', 2)
```

- Hanya `name` yang ada di `UPDATE`, karena hanya `name` yang berubah. Email-nya tidak dikirim lagi.
- Tanda `?` adalah **placeholder**. Nilainya dikirim terpisah (bagian di dalam kurung), jadi sebuah nilai tidak akan pernah dianggap sebagai SQL. Inilah yang melindungimu dari **SQL injection**, celah keamanan yang sering terjadi.
- `save()` yang kedua tidak mencetak apa pun: tidak ada yang berubah, jadi tidak ada SQL yang dijalankan sama sekali.

!!! tip "Lihat SQL-nya selama belajar"

    Buat engine dengan `create_engine("sqlite:///blog.db", echo=True)` untuk mencetak setiap perintah yang dikirim programmu. Ini cara tercepat memahami apa yang dilakukan setiap baris.

## Menghapus

```python
--8<-- "docs_src/tutorial/blog/crud.py:delete"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/crud.txt:12:12"
```

- **`await ada.delete()`** menghapus baris itu dari database. Karena `on_delete="CASCADE"`, postingan Ada akan ikut terhapus bersamanya; saat ini ia belum punya postingan.
- **`Author.query()`** memulai query atas semua baris di tabel, dan **`.count()`** menghitungnya tanpa memuat baris-barisnya.

## Program lengkapnya

??? example "crud.py"

    ```python title="crud.py"
    --8<-- "docs_src/tutorial/blog/crud.py"
    ```

Jalankan:

```bash
python crud.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/crud.txt"
```

## Mulai lagi dari database kosong

Kalau `crud.py` dijalankan untuk kedua kalinya, program akan gagal, karena `ada@example.com` sudah ada di tabel dan email harus unik. Selama belajar, kamu bisa mengosongkan database kapan saja:

```bash
lunarphase fresh --force
```

`fresh` menghapus **semua** tabel, lalu menjalankan semua migrasi lagi. Pakai hanya di database yang datanya tidak kamu perlukan, jangan pernah di database aplikasi sungguhan. Tanpa `--force`, perintah ini meminta konfirmasi dulu.

## Kesalahan umum

??? failure "`sqlite3.IntegrityError: UNIQUE constraint failed: authors.email`"

    Kamu mencoba membuat penulis dengan email yang sudah ada di tabel, misalnya karena menjalankan `crud.py` dua kali. Pakai email lain, atau mulai lagi dengan `lunarphase fresh --force`.

??? failure "`AttributeError: 'NoneType' object has no attribute 'name'`"

    `first()` tidak menemukan apa-apa dan mengembalikan `None`, lalu baris berikutnya memakainya seolah-olah itu seorang penulis. Periksa `None` lebih dulu (lihat [Membaca](#membaca)).

??? failure "Aku sudah mengubah atribut, tapi database masih menyimpan nilai lama"

    Mengubah atribut hanya mengubah object di programmu. Panggil `await obj.save()` untuk menuliskannya ke database.

??? failure "`TypeError` saat membuat object"

    Ada keyword argument yang bukan field model tersebut, misalnya `Author(nam="Ada")`. Cocokkan ejaannya dengan `models.py`.

## Terbiasa dengan framework lain?

??? tip "Terbiasa dengan Laravel?"

    | Eloquent | LunarPhaseORM |
    |---|---|
    | `Author::create(['name' => 'Ada', ...])` | `await Author.create(name="Ada", ...)` |
    | `$author->save()` | `await author.save()` |
    | `Author::all()` | `await Author.all()` |
    | `Author::where('email', $email)->first()` | `await Author.where(email=email).first()` |
    | `$author->isDirty()`, `getDirty()` | `author.is_dirty`, `author.get_dirty_changes()` |
    | `$author->delete()` | `await author.delete()` |
    | `Author::count()` | `await Author.query().count()` |

    Tidak ada `$fillable`: nama yang bukan field akan memunculkan `TypeError`, bukan diabaikan diam-diam.

??? tip "Terbiasa dengan Django atau SQLAlchemy?"

    - **Django:** `Author.objects.create(...)` menjadi `await Author.create(...)`, dan `Author.objects.filter(email=e).first()` menjadi `await Author.where(email=e).first()`. `save()` selalu hanya mengirim kolom yang berubah, seolah-olah `update_fields` dihitungkan untukmu.
    - **SQLAlchemy:** tidak perlu `session.add()` dan `session.commit()` untuk satu object: `await obj.save()` langsung menuliskannya. Untuk mengelompokkan beberapa perubahan dalam satu transaksi, pakai Unit of Work atau `engine.transaction()` (dibahas di bab berikutnya nanti).

---

**Ringkasan:** kamu membuat baris dengan `create()` dan `save()`, membacanya dengan `all()` dan `where(...).first()`, mengubahnya dengan mengganti atribut lalu menyimpan, dan menghapusnya dengan `delete()`. Kamu juga melihat bahwa hanya kolom yang berubah yang dikirim, dengan nilai yang dipisahkan dari SQL-nya.

**Berikutnya:** [4. Mencari data](04-finding-data.md), tempat kamu mengajukan pertanyaan yang lebih menarik ke blog yang lebih besar.
