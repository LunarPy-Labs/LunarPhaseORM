# Relasi

Relasi membuatmu bisa berpindah dari satu object ke object lain yang terkait: dari postingan ke penulisnya, dari penulis ke postingan-postingannya, dari postingan ke tag-tagnya. Panduan ini membahas cara mendeklarasikan setiap jenis relasi, cara membaca dan menghubungkan baris terkait, dan cara LunarPhaseORM memuatnya tanpa query "N+1".

!!! tip "Baru mengenal LunarPhaseORM?"

    [Bab 5](tutorial/05-relations.md) di tutorial memperkenalkan relasi dan sibling loading; [bab 6](tutorial/06-changing-models.md) menambahkan relasi many-to-many.

---

## Mendeklarasikan relasi {#declaring-relations}

| Relasi | Artinya | `await obj.relation` menghasilkan |
|---|---|---|
| `BelongsTo(Target, foreign_key=None)` | baris ini menyimpan key milik satu baris `Target` | sebuah `Target` atau `None` |
| `HasMany(Target, foreign_key=None)` | banyak baris `Target` menyimpan key milik baris ini | list berisi `Target` |
| `HasOne(Target, foreign_key=None)` | satu baris `Target` menyimpan key milik baris ini | sebuah `Target` atau `None` |
| `BelongsToMany(Target, through=..., foreign_key=None, related_key=None)` | baris-baris dihubungkan lewat tabel penghubung | list berisi `Target` |

```python
from lunarphase import BelongsTo, ForeignKeyField, HasMany, HasOne, Model, StringField

class Author(Model):
    name = StringField()
    posts = HasMany(lambda: Post)          # Post.author_id points here
    profile = HasOne(lambda: Profile)      # Profile.author_id points here

class Post(Model):
    title = StringField()
    author_id = ForeignKeyField(Author, on_delete="CASCADE", nullable=False)
    author = BelongsTo(Author)             # uses author_id

class Profile(Model):
    author_id = ForeignKeyField(Author, unique=True)
    bio = StringField()
```

- **Target-nya** adalah sebuah class, atau `lambda` yang mengembalikan class itu kalau class-nya didefinisikan lebih bawah di file (`lambda: Post`).
- **Foreign key-nya** ditemukan dari `ForeignKeyField` yang menunjuk ke model terkait. Berikan `foreign_key="..."` kalau tidak ada (hanya `IntegerField` biasa) atau ada lebih dari satu (`sender_id` dan `recipient_id`).
- **Relasi bukan kolom.** Menambah atau mengubah relasi tidak butuh migrasi; yang butuh hanya kolom `ForeignKeyField`.
- Dengan `ForeignKeyField`, database juga menjaga referensinya beserta aturan `on_delete`-nya. Lihat [Foreign key](models-and-fields.md#foreign-keys-foreignkeyfield).

### Many-to-many (`BelongsToMany`) {#many-to-many-belongstomany}

Relasi many-to-many berjalan lewat **tabel penghubung** (pivot table) yang berisi satu baris untuk setiap hubungan. Deklarasikan tabel itu sebagai model, supaya migrasi membuatnya beserta foreign key dan index unique-nya:

```python
from lunarphase import BelongsToMany, ForeignKeyField, Index

class Post(Model):
    title = StringField()
    tags = BelongsToMany(lambda: Tag, through=lambda: PostTag)

class Tag(Model):
    name = StringField()
    posts = BelongsToMany(Post, through=lambda: PostTag)

class PostTag(Model):
    __tablename__ = "post_tags"
    post_id = ForeignKeyField(Post, on_delete="CASCADE", nullable=False)
    tag_id = ForeignKeyField(Tag, on_delete="CASCADE", nullable=False)
    __indexes__ = [Index("post_id", "tag_id", unique=True)]
```

Kolom-kolom tabel penghubung ditemukan dari `ForeignKeyField`-nya (kalau tidak ada, dipakai `post_id` / `tag_id` dari nama class-nya). Kamu bisa menyebut namanya sendiri dengan `foreign_key=` (sisi pemilik) dan `related_key=` (sisi lainnya); model yang berelasi dengan dirinya sendiri membutuhkan keduanya. `through=` juga menerima nama tabel kalau tabel penghubungnya tidak punya model:

```python
class User(Model):
    name = StringField()
    following = BelongsToMany(lambda: User, through="follows", foreign_key="follower_id", related_key="followed_id")
```

---

## Membaca baris terkait {#reading-related-rows}

```python
author = await Author.where(id=1).first()
posts = await author.posts        # List[Post]
profile = await author.profile    # Optional[Profile]

post = await Post.where(id=10).first()
author = await post.author        # Optional[Author]
tags = await post.tags            # List[Tag]
```

Relasi dibaca dengan `await`, karena mungkin perlu menjalankan query ke database. Tanpa `await`, kamu mendapat coroutine, bukan baris-barisnya.

## Menghubungkan baris many-to-many {#linking-many-to-many-rows}

`post.tags` bisa di-`await`, dan method-method-nya mengubah isi tabel penghubung. Berikan object atau primary key:

```python
await post.tags.attach(python, sql)          # adds links; already linked tags are skipped
await post.tags.attach(rust.id, added_by=7)  # keyword arguments fill extra columns of the link table
await post.tags.detach(sql)                  # removes that link
await post.tags.detach()                     # removes every link of this post
result = await post.tags.sync([python, rust])
# {"attached": [rust.id], "detached": [...]}: exactly these tags are linked afterwards
```

- `attach()` dan `detach()` mengembalikan jumlah hubungan yang ditambahkan atau dihapus. `attach()` dan `sync()` berjalan dalam satu transaksi.
- Dengan model penghubung, hubungan baru mendapat nilai default dari field-field-nya (`bulk_create()`), tetapi hook-nya tidak berjalan. Hubungan dihapus dengan `DELETE`.
- Method-method ini menghapus cache `tags` milik `post`. Object lain yang sudah memuat relasi itu (misalnya `tag.posts`) tetap memakai list yang sudah tersimpan sampai dimuat ulang atau sampai `clear_relation_cache()` dipanggil.
- Baris terkait dari model `SoftDeletes` yang sudah dihapus tidak ikut di `await post.tags`.

---

## Cara baris terkait dimuat {#how-related-rows-are-loaded}

### Masalah N+1 {#the-n1-problem}

Loop yang membaca relasi dari setiap baris adalah jebakan performa klasik: satu query untuk daftarnya, lalu satu query lagi untuk setiap baris.

```python
authors = await Author.all()
for author in authors:
    posts = await author.posts   # many ORMs: one query per author
```

Dengan 100 penulis, itu berarti 101 query. LunarPhaseORM hanya menjalankan **dua**, berapa pun jumlah penulisnya, berkat sibling loading.

### Sibling loading {#sibling-loading}

Object-object yang dikembalikan oleh query yang sama saling *bersaudara* (siblings). Saat sebuah relasi pertama kali dibaca pada salah satunya, LunarPhaseORM memuat relasi itu untuk **semua** saudaranya dengan satu query `IN (...)` dan menyimpan hasilnya di masing-masing object:

```python
authors = await Author.all()                  # SELECT * FROM authors
for author in authors:
    posts = await author.posts                # 1st iteration: SELECT * FROM posts WHERE author_id IN (...)
    print(author.name, len(posts))            # later iterations: served from memory
```

- Ini berlaku untuk `HasMany`, `HasOne`, `BelongsTo`, dan `BelongsToMany`, dan bisa bertingkat. Postingan yang dimuat di atas juga bersaudara, jadi `for post in await author.posts: await post.comments` hanya menambah satu query untuk semua komentar.
- **Object tunggal.** Object yang bukan bagian dari hasil berisi banyak baris, misalnya dari `first()` atau `create()`, tidak punya saudara. Setiap akses menjalankan query lagi, dan tidak ada yang disimpan.
- **Memori.** Saudara-saudara dilacak dengan weak reference. Menyimpan satu object tidak membuat seluruh hasilnya tetap ada di memori, dan hanya object yang masih hidup yang dimuat.
- **Mematikannya.** Untuk hasil besar yang hanya sedikit relasinya kamu pakai, gunakan `Author.query().sibling_loading(False).all()`.

### Memuat lebih awal: `with_relations()` {#loading-in-advance-with_relations}

Muat relasi bersamaan dengan baris-barisnya, sebelum kodemu membacanya:

```python
authors = await Author.with_relations("posts").all()   # 2 queries: authors, then their posts

for author in authors:
    for post in await author.posts:                     # still awaited, but served from memory
        print(f"- {author.name}: {post.title}")
```

`with_relations()` bisa dipakai untuk semua jenis relasi dan menerima beberapa nama sekaligus (`with_relations("posts", "profile")`). Nama relasi yang tidak dikenal memunculkan `ValueError`.

Sambungkan nama-nama dengan titik untuk memuat relasi dari baris terkait, satu query per relasi di setiap tingkat:

```python
authors = await Author.with_relations("posts.comments.author", "posts.tags").all()
# 5 queries: authors, posts, comments, the comments' authors, tags

for author in authors:
    for post in await author.posts:            # from memory
        for comment in await post.comments:    # from memory
            print((await comment.author).name)  # from memory
```

`"posts.comments"` juga memuat `posts`. Baris yang relasinya kosong (atau foreign key-nya `NULL`) tidak punya apa pun yang dimuat di bawahnya. Baris yang dipakai bersama oleh beberapa induk (tag yang sama di dua postingan) hanya dimuat sekali.

**Kapan lebih baik memakainya daripada sibling loading:** saat kamu mengoper object-object itu ke kode yang membaca relasinya belakangan (template, serializer), dan untuk menyatakan secara eksplisit apa saja yang dibutuhkan sebuah halaman.

### Akses bersamaan {#concurrent-access}

Untuk object yang tidak bersaudara, pembacaan relasi yang sedang menunggu pada saat yang sama digabung menjadi satu query:

```python
authors = [await Author.where(id=i).first() for i in (1, 2, 3)]   # three single objects

# All accesses start concurrently, so they are combined into ONE query:
# SELECT * FROM posts WHERE posts.author_id IN (?, ?, ?)
all_posts = await asyncio.gather(*(author.posts for author in authors))
```

Hasil yang digabung dengan cara ini tidak disimpan: membaca relasinya lagi menjalankan query baru.

### Cache dan penyegaran {#caching-and-refreshing}

- Relasi yang dimuat oleh sibling loading atau `with_relations()` tetap tersimpan di object-nya. Baris yang ditambahkan belakangan tidak muncul di dalamnya.
- `obj.clear_relation_cache("posts")` melupakan satu relasi, `obj.clear_relation_cache()` melupakan semuanya; pembacaan berikutnya menjalankan query lagi. Memuat object-nya lagi juga memberimu relasi yang segar.
- Perubahan foreign key ikut terdeteksi: setelah `post.author_id = 2`, `await post.author` memuat penulis yang baru.
- `ON DELETE CASCADE` dan `SET NULL` berjalan di database dan tidak memperbarui object maupun cache di memori.
