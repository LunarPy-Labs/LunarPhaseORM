# 5. Relasi antar tabel

!!! abstract "Di bab ini"

    - Berpindah dari postingan ke penulisnya, dan dari penulis ke postingan-postingannya
    - Memahami masalah "query N+1", dan kenapa LunarPhaseORM menghindarinya
    - Memuat baris terkait lebih awal dengan `with_relations()`
    - Mengetahui kapan relasi yang sudah dimuat dipakai ulang, dan cara menyegarkannya

---

## Deklarasikan relasinya

Sejauh ini sebuah postingan hanya mengenal penulisnya sebagai angka, `author_id`. **Relasi** membuatmu bisa berpindah dari satu object ke object lain: dari postingan ke object `Author`-nya, dari penulis ke list berisi object `Post`.

Tambahkan baris-baris yang ditandai ke `models.py`:

```python title="models.py" hl_lines="1 7 15"
--8<-- "docs_src/tutorial/models/05.py"
```

`author = BelongsTo(Author)`
:   "Setiap postingan **dimiliki oleh** satu penulis." Relasi ini memakai kolom `author_id` di postingan, yang ditemukan LunarPhaseORM sendiri karena kolom itu adalah `ForeignKeyField` yang menunjuk ke `Author`.

`posts = HasMany(lambda: Post)`
:   "Seorang penulis **punya banyak** postingan." Kolom `author_id` di `Post` ditemukan dengan cara yang sama.

    Kenapa `lambda: Post`? `Author` didefinisikan sebelum `Post`, jadi ketika Python membaca class `Author`, nama `Post` belum ada. `lambda: Post` adalah function kecil yang mencari nama itu nanti, saat relasinya pertama kali dipakai.

Jenis-jenis relasi:

| Relasi | Artinya | Contoh | Hasilnya |
|---|---|---|---|
| `BelongsTo` | baris ini menunjuk ke satu baris di tabel lain | penulis sebuah postingan | satu object, atau `None` |
| `HasMany` | banyak baris di tabel lain menunjuk ke baris ini | postingan seorang penulis | list |
| `HasOne` | satu baris di tabel lain menunjuk ke baris ini | profil seorang penulis | satu object, atau `None` |
| `BelongsToMany` | many-to-many, lewat tabel penghubung | postingan dan tag | list (bab berikutnya) |

## Kali ini tanpa migrasi

Relasi bukan kolom: relasi hanya memakai `author_id`, yang sudah ada. Coba tetap minta migrasi:

```bash
lunarphase make:migration add_relations
```

```text title="Output"
--8<-- "docs_src/tutorial/output/make-migration-relations.txt"
```

Tidak ada file yang dibuat; tabel-tabelnya tetap seperti sebelumnya.

Program di bab ini adalah `relations.py`. Seperti `finding_data.py`, program ini menambahkan data contoh lebih dulu, jadi mulai dari database kosong dengan `lunarphase fresh --force`. File lengkapnya ada di [akhir bab ini](#program-lengkapnya).

## Dari postingan ke penulisnya

```python
--8<-- "docs_src/tutorial/blog/relations.py:belongs_to"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt:1:2"
```

- `post.author_id` hanyalah angka yang tersimpan di baris itu.
- `await post.author` memberimu object `Author` yang ditunjuknya. Butuh `await` karena mungkin perlu bertanya ke database.

## Dari penulis ke postingan-postingannya

```python
--8<-- "docs_src/tutorial/blog/relations.py:has_many"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt:3:3"
```

`await ada.posts` mengembalikan list berisi object `Post`, yaitu postingan yang `author_id`-nya adalah `id` milik Ada.

## Masalah N+1, dan kenapa kamu tidak mengalaminya

Tugas yang sangat umum: menampilkan setiap penulis beserta postingannya.

```python
--8<-- "docs_src/tutorial/blog/relations.py:loop"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt:4:8"
```

`engine.echo` menunjukkan bahwa loop itu hanya mengirim **dua** query.

Banyak ORM akan mengirim satu query untuk para penulis, lalu **satu query lagi per penulis** di dalam loop: 1 + N query, yang terkenal sebagai **"masalah N+1"**. Dengan 3 penulis berarti 4 query; dengan 100 penulis, 101. Setiap query adalah perjalanan bolak-balik ke database, jadi halaman yang menampilkan 100 penulis dari database berjarak 1 ms menunggu setidaknya sepersepuluh detik tanpa guna. Obat yang biasa adalah ingat untuk memuat relasinya lebih awal, dan bug yang biasa adalah lupa melakukannya.

LunarPhaseORM menghindarinya sendiri. Ketiga penulis datang dari satu query yang sama, jadi mereka **bersaudara** (*siblings*). Saat loop pertama kali membaca `author.posts`, LunarPhaseORM memuat postingan **semua** saudaranya sekaligus (`WHERE posts.author_id IN (1, 2, 3)`) dan membagikannya ke masing-masing penulis. Putaran berikutnya membaca dari memori. Ini disebut **sibling loading**, dan aktif secara default.

## Memuat lebih awal: `with_relations()`

Kamu juga bisa meminta sebuah relasi di awal:

```python
--8<-- "docs_src/tutorial/blog/relations.py:eager"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt:9:14"
```

`with_relations("author")` memuat penulis setiap postingan tepat setelah postingannya, dengan satu query tambahan, sebelum loop-mu dimulai. Setelah itu, `await post.author` tidak pernah bertanya ke database.

Di sini keduanya mengirim dua query yang sama. `with_relations()` berguna ketika:

- kamu mengoper object-object itu ke tempat lain, misalnya ke respons web, dan ingin semuanya sudah dimuat sebelumnya;
- kamu butuh relasi dari relasi: `Author.with_relations("posts.tags")` memuat postingan, lalu tag-tagnya.

## Relasi yang sudah dimuat akan diingat

```python
--8<-- "docs_src/tutorial/blog/relations.py:cache"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt:15:17"
```

Setelah dimuat, `grace.posts` disimpan di object-nya, jadi membacanya lagi tidak memakan biaya. Sisi lainnya: postingan yang dibuat belakangan tidak ada di list itu.

- `grace.clear_relation_cache("posts")` melupakan list yang sudah dimuat, sehingga `await grace.posts` berikutnya bertanya lagi ke database. Tanpa argumen, semua relasi object itu dilupakan.
- Memuat Grace lagi dengan query baru juga memberimu relasi yang segar.
- Object yang datang sendirian, dari `first()` atau `create()`, tidak punya saudara. Relasinya dimuat setiap kali diakses dan tidak disimpan.

## Program lengkapnya

??? example "relations.py"

    ```python title="relations.py"
    --8<-- "docs_src/tutorial/blog/relations.py"
    ```

```bash
lunarphase fresh --force
python relations.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt"
```

## Kesalahan umum

??? failure "`<coroutine object DeferredAutoBatcher.load at 0x...>` atau `AttributeError: 'coroutine' object has no attribute 'name'`"

    Sebuah relasi dipakai tanpa `await`: `post.author.name`. Tulis `(await post.author).name`, atau lebih dulu `author = await post.author`.

??? failure "`NameError: name 'Post' is not defined`"

    Sebuah relasi menyebut class yang baru didefinisikan lebih bawah di file: `HasMany(Post)` di dalam `Author`. Tulis `HasMany(lambda: Post)`.

??? failure "Baris baru tidak muncul di sebuah relasi"

    Relasinya dimuat sebelum baris itu ditambahkan, dan list yang sudah dimuat dipakai ulang. Panggil `obj.clear_relation_cache("posts")` atau muat ulang object-nya.

## Terbiasa dengan framework lain?

??? tip "Terbiasa dengan Laravel?"

    | Eloquent | LunarPhaseORM |
    |---|---|
    | `public function author() { return $this->belongsTo(Author::class); }` | `author = BelongsTo(Author)` |
    | `public function posts() { return $this->hasMany(Post::class); }` | `posts = HasMany(lambda: Post)` |
    | `$post->author` | `await post.author` |
    | `$author->posts` | `await author.posts` |
    | `Post::with('author')->get()` | `await Post.with_relations("author").all()` |
    | `Author::with('posts.tags')` | `Author.with_relations("posts.tags")` |

    Laravel 12.8 menambahkan `automaticallyEagerLoadRelationships()`, yang bekerja seperti sibling loading. Di LunarPhaseORM, fitur ini aktif secara default.

??? tip "Terbiasa dengan Django atau SQLAlchemy?"

    - **Django:** sebuah `ForeignKey` memberimu dua arah sekaligus (`post.author`, `author.post_set`). Di sini kamu mendeklarasikan setiap arah yang kamu butuhkan. `select_related()` dan `prefetch_related()` keduanya menjadi `with_relations()`. Django menjalankan satu query per object di dalam loop kecuali kamu melakukan prefetch; sibling loading membuat loop tetap murah tanpa itu.
    - **SQLAlchemy:** `relationship()` menjadi `BelongsTo` / `HasMany`. Di SQLAlchemy async, membaca relasi yang belum dimuat memunculkan `MissingGreenlet` kecuali kamu memakai `selectinload()` atau `awaitable_attrs`. Di sini `await post.author` selalu bisa dipakai, dan saudara-saudaranya dimuat bersamaan, mirip dengan `selectinload()`.

---

**Ringkasan:** kamu mendeklarasikan relasi `BelongsTo` dan `HasMany` (tanpa migrasi), mengikutinya dengan `await`, melihat sibling loading mengubah N+1 query menjadi dua, memuat relasi lebih awal dengan `with_relations()`, dan menyegarkan relasi yang sudah dimuat dengan `clear_relation_cache()`.

**Berikutnya:** [6. Mengubah model](06-changing-models.md), tempat blog mendapat tag dan penghitung kunjungan.
