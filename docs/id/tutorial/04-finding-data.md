# 4. Mencari data

!!! abstract "Di bab ini"

    - Menyaring baris dengan kondisi
    - Menggabungkan kondisi dengan AND dan OR
    - Mengurutkan, membatasi, dan menghitung hasil
    - Membagi hasil menjadi halaman
    - Menyusun query selangkah demi selangkah dan memakainya ulang

---

## Data contoh

Pertanyaan akan lebih menarik kalau datanya lebih banyak. Mulai dari database kosong:

```bash
lunarphase fresh --force
```

```text title="Output"
--8<-- "docs_src/tutorial/output/fresh.txt"
```

Lalu buat `sample_data.py`. File ini menambahkan tiga penulis dan enam postingan, hanya dengan apa yang sudah kamu pelajari di bab sebelumnya:

```python title="sample_data.py"
--8<-- "docs_src/tutorial/blog/sample_data.py"
```

- Perhatikan `author_id=ada.id`: sebuah postingan dihubungkan dengan penulisnya dengan menyimpan `id` si penulis di kolom foreign key.
- `add_sample_data()` adalah async function biasa, jadi program lain bisa meng-import dan memanggilnya.
- Baris-baris terakhir membuat file ini juga bisa dijalankan sendiri: `python sample_data.py` mengisi database yang kosong. Baris `if __name__ == "__main__":` hanya bernilai benar ketika file ini dijalankan langsung, bukan ketika di-import oleh file lain.

Program di bab ini, `finding_data.py`, memanggil `add_sample_data()` lebih dulu, baru kemudian mengajukan pertanyaan-pertanyaannya. File lengkapnya ada di [akhir bab ini](#program-lengkapnya).

## Menyaring dengan `where()`

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:where"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:1:2"
```

`where()` menerima kondisi dalam dua gaya. Keduanya menghasilkan SQL yang sama, `WHERE posts.published = ?`:

- **Ekspresi**, ditulis dengan class-nya: `Post.published == True`. Bisa dipakai dengan semua operator perbandingan.
- **Keyword**, `published=False`: lebih pendek, tapi hanya untuk "sama dengan".

`[post.title for post in published]` adalah list comprehension Python biasa: mengumpulkan judul setiap postingan.

!!! note "Kenapa `== True` dan bukan `is True`?"

    LunarPhaseORM bisa memberi arti baru pada `==` untuk `Post.published`, tapi Python tidak mengizinkan siapa pun mengubah `is`. `Post.published is True` hanyalah `False`, dan `where()` menolaknya. Pemeriksa kode seperti flake8 mungkin memberi peringatan untuk `== True`; pakai gaya keyword, `where(published=True)`, kalau kamu lebih suka.

## Beberapa kondisi: AND

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:and"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:3:3"
```

Pisahkan kondisi dengan koma, dan sebuah baris harus cocok dengan **semuanya**. Di sini: postingan yang ditulis Grace **dan** sudah terbit.

## Salah satu kondisi: OR

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:or"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:4:4"
```

- **`or_(a, b)`** cocok dengan baris yang memenuhi **setidaknya satu** kondisi. Import dengan `from lunarphase import or_`. (`and_` dan `not_` juga tersedia.)
- **`ilike("%bug%")`** mencocokkan teks dengan sebuah **pola**. `%` berarti "teks apa saja, atau tidak ada", jadi `%bug%` berarti "mengandung *bug*". Huruf `i` berarti *insensitive*: huruf besar dan kecil dianggap sama, jadi "Bug" juga ditemukan.

!!! info "`ilike()` atau `like()`?"

    `like()` mengikuti aturan masing-masing database: SQLite mengabaikan huruf besar-kecil, PostgreSQL tidak. `ilike()` mengabaikan huruf besar-kecil di semua database, jadi jawabannya sama di mana pun. Lihat [Database Differences](../database-differences.md) untuk detailnya.

## Operator lainnya

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:operators"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:5:7"
```

Postingan contoh tidak punya `body`, jadi keenamnya cocok dengan `is_null()`. Operator yang bisa kamu pakai di kondisi:

| Tulis | Artinya | SQL |
|---|---|---|
| `Post.id == 1` | sama dengan | `=` |
| `Post.id != 1` | tidak sama dengan | `!=` |
| `Post.id < 3`, `Post.id <= 3` | kurang dari (atau sama dengan) | `<`, `<=` |
| `Post.id > 3`, `Post.id >= 3` | lebih dari (atau sama dengan) | `>`, `>=` |
| `Post.id.between(2, 4)` | dari 2 sampai 4, keduanya termasuk | `BETWEEN` |
| `Author.name.in_(["Ada", "Grace"])` | salah satu nilai di list | `IN (...)` |
| `Author.name.not_in([...])` | bukan salah satu nilai di list | `NOT IN (...)` |
| `Post.title.ilike("%git%")` | cocok dengan pola, tanpa membedakan huruf besar-kecil | `LIKE` / `ILIKE` |
| `Post.body.is_null()` | tidak punya nilai | `IS NULL` |
| `Post.body.is_not_null()` | punya nilai | `IS NOT NULL` |

`Post.body == None` juga bisa dipakai dan menjadi `IS NULL`.

## Mengurutkan dan membatasi

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:order"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:8:9"
```

- **`order_by("title")`** mengurutkan berdasarkan judul, dari A ke Z. Tambahkan `"desc"` untuk membalik urutannya: `order_by("id", "desc")` menaruh `id` tertinggi, yaitu postingan terbaru, di depan.
- **`limit(3)`** menyisakan paling banyak tiga baris.
- **`first()`** setelah `order_by()` memberimu "yang terbaru", "yang termurah", dan seterusnya.

Tanpa `order_by()`, database mengembalikan baris dengan urutan yang paling praktis baginya. Selalu urutkan kalau urutannya penting.

## Menghitung dan memeriksa

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:count"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:10:11"
```

- **`count()`** mengembalikan jumlah baris yang cocok.
- **`exists()`** mengembalikan `True` kalau setidaknya ada satu baris yang cocok.

Keduanya meminta jawabannya langsung ke database tanpa memuat baris-barisnya, jauh lebih cepat daripada `len(await ....all())` di tabel yang besar.

## Halaman

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:paginate"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:12:12"
```

Daftar di situs web biasanya dibagi menjadi beberapa halaman. `paginate(page=2, per_page=4)` mengembalikan tiga hal sekaligus:

- baris-baris di halaman itu (di sini, postingan 5 dan 6);
- jumlah total baris yang cocok (6);
- jumlah halaman (2).

Halaman dinomori mulai dari 1. Urutkan query-nya lebih dulu, supaya setiap baris muncul tepat di satu halaman.

## Menyusun query selangkah demi selangkah

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:reuse"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:13:14"
```

Query adalah object yang bisa kamu simpan di variabel:

- **`Post.where(...)`**, **`Post.query()`**, `order_by()`, `limit()`, dan yang lainnya menyusun query. Belum ada yang dikirim ke database.
- Masing-masing mengembalikan query **baru**, jadi `published` tidak berubah setelah `published.order_by(...)` dan bisa dipakai lagi.
- Query dijalankan ketika kamu meng-`await` salah satu dari **`all()`**, **`first()`**, **`count()`**, **`exists()`**, atau **`paginate()`**.

Dengan begitu kamu bisa menyusun query dalam beberapa langkah, misalnya menambahkan filter hanya kalau kotak pencarian diisi.

## Program lengkapnya

??? example "finding_data.py"

    ```python title="finding_data.py"
    --8<-- "docs_src/tutorial/blog/finding_data.py"
    ```

```bash
python finding_data.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt"
```

Untuk menjalankannya lagi, mulai dengan `lunarphase fresh --force`, karena data contoh hanya bisa ditambahkan sekali.

## Kesalahan umum

??? failure "`TypeError: Expected a condition such as User.age > 18, got False`"

    Kondisinya sudah dihitung oleh Python sebelum sampai ke `where()`, sehingga `where()` hanya menerima `True` atau `False` biasa. Ini terjadi kalau kamu memakai `is` (`Post.published is True`) atau menulis kondisi dengan object, bukan class (`post.published == True`). Tulis kondisi dengan class dan `==`: `Post.published == True`.

??? failure "Pencarian dengan pola tidak menemukan apa-apa"

    `ilike("bug")` tanpa `%` hanya cocok dengan teks "bug" persis. Pakai `%bug%` untuk "mengandung", `bug%` untuk "diawali", dan `%bug` untuk "diakhiri".

??? failure "Urutan hasilnya berbeda-beda setiap kali"

    Tambahkan `order_by()`. Tanpanya, urutannya diserahkan ke database.

## Terbiasa dengan framework lain?

??? tip "Terbiasa dengan Laravel?"

    | Eloquent | LunarPhaseORM |
    |---|---|
    | `Post::where('published', true)->get()` | `await Post.where(published=True).all()` |
    | `->where('id', '<=', 2)` | `.where(Post.id <= 2)` |
    | `->orWhere(...)` | `or_(...)`, atau `.or_where(...)` |
    | `->whereIn('name', [...])` | `.where(Author.name.in_([...]))` |
    | `->whereNull('body')` | `.where(Post.body.is_null())` |
    | `->orderBy('title')`, `->latest('id')` | `.order_by("title")`, `.order_by("id", "desc")` |
    | `->take(3)` | `.limit(3)` |
    | `->count()`, `->exists()` | `await ....count()`, `await ....exists()` |
    | `->paginate(4)` | `await ....paginate(page=2, per_page=4)`, yang mengembalikan `(items, total, pages)` |

??? tip "Terbiasa dengan Django atau SQLAlchemy?"

    - **Django:** `filter(published=True)` menjadi `where(published=True)`; `Q(a) | Q(b)` menjadi `or_(a, b)`; `title__icontains="bug"` menjadi `Post.title.ilike("%bug%")`; `order_by("-id")` menjadi `order_by("id", "desc")`; slicing `[:3]` menjadi `limit(3)`. Seperti `QuerySet`, query bersifat lazy dan baru dijalankan saat di-`await`.
    - **SQLAlchemy:** kondisinya ditulis dengan cara yang sama (`Post.id <= 2`, `or_(...)`, `in_()`; `is_(None)` menjadi `is_null()`), tapi kamu memanggil method di model, bukan mengoper `select(Post)` ke session, dan hasilnya langsung berupa object model, tanpa `.scalars()`.

---

**Ringkasan:** kamu menyaring dengan `where()`, menggabungkan kondisi dengan koma (AND) dan `or_()` (OR), memakai operator perbandingan dan pola, mengurutkan dengan `order_by()`, membatasi dengan `limit()`, menghitung dengan `count()` dan `exists()`, membagi halaman dengan `paginate()`, dan memakai ulang sebuah query.

**Berikutnya:** [5. Relasi antar tabel](05-relations.md), tempat postingan dan penulis terhubung sebagai object. Untuk semua opsi query, lihat referensi [Query Builder](../query-builder.md) (dalam bahasa Inggris).
