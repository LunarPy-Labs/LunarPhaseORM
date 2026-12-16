# Model dan field

Model adalah class Python yang menggambarkan satu tabel; field-fieldnya adalah kolom-kolom tabel itu, dan object-objectnya adalah baris-barisnya. Panduan ini membahas cara mendefinisikan model, semua jenis field beserta opsinya, foreign key, index, menyimpan dan menghapus, hook, soft delete, base class, dan membuat schema Pydantic.

!!! tip "Baru mengenal LunarPhaseORM?"

    [Bab 2](tutorial/02-models-and-migrations.md) di tutorial memperkenalkan model, dan [bab 3](tutorial/03-crud.md) menjelaskan cara menyimpan dan menghapusnya.

---

## Mendefinisikan model {#defining-a-model}

```python
from lunarphase import BooleanField, Model, StringField

class Article(Model):
    title = StringField(nullable=False)
    published = BooleanField(default=False)
```

| Di database | Di Python |
|---|---|
| tabel `articles` | class `Article` |
| kolom `title` | field `title = StringField(...)` |
| satu baris | satu object: `Article(title="Hello")` |

Tabel dibuat dan diubah oleh [migrasi](migrations-cli.md) yang dibuat dari model-modelmu.

### Nama tabel {#table-names}

Nama tabel adalah nama class dalam huruf kecil, ditambah huruf `s`:

| Class | Tabel |
|---|---|
| `Article` | `articles` |
| `BlogPost` | `blogposts` |
| `Category` | `categorys` |

Isi `__tablename__` setiap kali nama otomatisnya bukan yang kamu inginkan:

```python
class Category(Model):
    __tablename__ = "categories"
```

### Primary key {#primary-keys}

Setiap baris butuh **primary key**, yaitu kolom yang mengenali baris itu.

- **Otomatis:** model tanpa primary key mendapat `id`, sebuah integer yang diberikan database (1, 2, 3, ...).
- **Integer yang ditulis sendiri:** `id = PrimaryKeyField()` mendeklarasikan kolom yang sama secara eksplisit. `PrimaryKeyField(auto_increment=False)` menjadikannya integer yang kamu isi sendiri.
- **Natural key:** field apa pun dengan `primary_key=True`, misalnya sebuah kode:

    ```python
    class Country(Model):
        code = StringField(primary_key=True)   # "ID", "NL", ...: no automatic id
        name = StringField(nullable=False)

    await Country.create(code="ID", name="Indonesia")
    ```

Subclass mewarisi primary key milik class induknya.

---

## Jenis field {#field-types}

```python
from lunarphase import (
    BooleanField, DateTimeField, FloatField, ForeignKeyField,
    IntegerField, JSONField, PrimaryKeyField, StringField,
)
```

| Field | Nilai Python | SQLite | PostgreSQL | MySQL |
|---|---|---|---|---|
| `StringField` | `str`, sampai 255 karakter | `VARCHAR(255)` | `VARCHAR(255)` | `VARCHAR(255)` |
| `IntegerField` | `int` | `INTEGER` | `INTEGER` | `INTEGER` |
| `FloatField` | `float` | `REAL` | `DOUBLE PRECISION` | `REAL` (8 byte) |
| `BooleanField` | `bool` | `BOOLEAN` | `BOOLEAN` | `BOOLEAN` |
| `DateTimeField` | `datetime` | teks ISO-8601 | `TIMESTAMP` | `DATETIME` |
| `JSONField` | `dict`, `list`, `str`, angka, `bool`, `None` | `JSON` | `JSONB` | `JSON` |
| `ForeignKeyField` | key dari baris yang dirujuk | tipe key-nya + `REFERENCES` | sama | sama |
| `PrimaryKeyField` | `int` | `INTEGER PRIMARY KEY AUTOINCREMENT` | `SERIAL PRIMARY KEY` | `INT AUTO_INCREMENT PRIMARY KEY` |

- Di semua database, nilai dikembalikan sebagai tipe Python: `bool` (bukan `0`/`1`), `datetime` (bukan teks), dan JSON yang sudah di-decode.
- Isi `JSONField` dengan object Python; LunarPhaseORM meng-encode-nya untukmu. Jangan panggil `json.dumps()` sendiri.
- **Belum tersedia:** `DecimalField` (uang), `UUIDField`, `EnumField`, `DateField`, `TimeField`, `TextField` tanpa batas 255 karakter, dan `BinaryField`. Semuanya sudah direncanakan. Sementara itu, simpan uang sebagai integer dalam satuan sen.

!!! warning "Zona waktu"

    Simpan nilai `DateTimeField` sebagai datetime UTC yang naive, yaitu tanpa zona waktu (`datetime.now(timezone.utc).replace(tzinfo=None)`). Nilai yang punya zona waktu disimpan apa adanya, jadi kalau dicampur dengan nilai naive, atau dengan offset lain, urutan dan perbandingannya di SQLite menjadi salah.

## Opsi field {#field-options}

Semua field kecuali `PrimaryKeyField` menerima:

| Opsi | Default | Arti |
|---|---|---|
| `nullable` | `True` | `False` membuat nilainya wajib diisi (`NOT NULL`). |
| `default` | `None` | Dipakai ketika tidak ada nilai yang diberikan. Function dipanggil untuk setiap object baru (`default=make_code`, tanpa tanda kurung), sedangkan `[]` atau `{}` disalin, tidak pernah dipakai bersama. |
| `unique` | `False` | Tidak boleh ada dua baris dengan nilai yang sama ([index](#indexes-and-unique-columns)). Tidak bisa dipakai di `JSONField`. |
| `index` | `False` | Membuat index, supaya pencarian berdasarkan kolom ini lebih cepat. Tidak bisa dipakai di `JSONField`. |
| `primary_key` | `False` | Menjadikan field ini primary key ([lihat di atas](#primary-keys)). Tidak bisa dipakai di `JSONField` atau `ForeignKeyField`. |

`ForeignKeyField` menambahkan `target` dan `on_delete` ([lihat di bawah](#foreign-keys-foreignkeyfield)).

---

## Foreign key (`ForeignKeyField`) {#foreign-keys-foreignkeyfield}

`ForeignKeyField` adalah kolom yang menyimpan primary key milik model lain. Migrasi membuat constraint `FOREIGN KEY` untuknya, jadi database sendiri yang menjaga datanya tetap konsisten:

```python
class Author(Model):
    name = StringField(nullable=False)
    posts = HasMany(lambda: Post)                  # foreign_key= found automatically

class Post(Model):
    author_id = ForeignKeyField(Author, on_delete="CASCADE", nullable=False)
    author = BelongsTo(Author)                     # uses author_id

class Comment(Model):
    post_id = ForeignKeyField(lambda: Post, on_delete="CASCADE", nullable=False)   # lambda: defined later

class Profile(Model):
    author_id = ForeignKeyField(Author, on_delete="SET NULL")    # nullable by default
```

| `on_delete` | Ketika baris yang dirujuk dihapus |
|---|---|
| `"RESTRICT"` (default) | penghapusan gagal selama masih ada baris yang merujuknya |
| `"CASCADE"` | baris-baris yang merujuknya ikut terhapus (beserta anak-anak `CASCADE` milik mereka) |
| `"SET NULL"` | kolomnya diisi `NULL`; butuh `nullable=True` |
| `"NO ACTION"` | seperti `RESTRICT`, tapi diperiksa di akhir perintah |

- Menyisipkan atau mengubah baris yang menunjuk ke parent yang tidak ada akan gagal dengan integrity error dari driver, di semua database. SQLite menegakkan foreign key karena LunarPhaseORM menyalakan `PRAGMA foreign_keys` di koneksi-koneksinya.
- Tipe kolomnya mengikuti primary key target (`INTEGER` untuk `id` otomatis, `VARCHAR(255)` untuk key berupa `StringField`).
- `ON DELETE` dijalankan di database. Object yang sudah dimuat di memori tidak ikut diperbarui, begitu juga relasi yang sudah di-cache di object itu: jalankan query lagi untuk melihat hasilnya.
- Relasi (`BelongsTo`, `HasMany`, `HasOne`) memakai `ForeignKeyField` yang menunjuk ke model terkait kalau `foreign_key=` tidak diisi. Kalau sebuah model punya beberapa foreign key ke model yang sama (`sender_id`, `recipient_id`), isi `foreign_key=`.
- `IntegerField` biasa tetap bisa dipakai dengan relasi (`foreign_key="author_id"`), hanya saja tanpa constraint.
- `ForeignKeyField(..., unique=True)` membuat relasi one-to-one.

Lihat [Relasi](relations-and-batching.md) untuk cara memakainya, dan [Migrasi](migrations-cli.md#foreign-keys-in-migrations) untuk cara constraint-nya dibuat dan diubah.

## Index dan kolom unique {#indexes-and-unique-columns}

Semua field kecuali `PrimaryKeyField` dan `JSONField` menerima `unique=True` (index `UNIQUE`) dan `index=True` (index biasa). Index yang mencakup beberapa kolom ditulis di `__indexes__`:

```python
from lunarphase import Index

class Person(Model):
    __tablename__ = "people"
    email = StringField(unique=True)            # uq_people_email
    tenant_id = IntegerField(index=True)        # ix_people_tenant_id
    last_name = StringField()
    first_name = StringField()

    __indexes__ = [
        Index("last_name", "first_name"),                       # ix_people_last_name_first_name
        Index("tenant_id", "email", unique=True),               # unique per tenant
        Index("tenant_id", "last_name", name="people_by_name"),  # your own name
    ]
```

- Migrasi membuatnya dengan `CREATE [UNIQUE] INDEX`, lalu menambahkan, menghapus, atau membuat ulang index ketika modelnya berubah. Ini juga berlaku untuk tabel yang sudah ada, termasuk di SQLite.
- Nama default-nya `ix_<table>_<columns>` dan `uq_<table>_<columns>`, dipendekkan dengan hash kalau lebih dari 60 karakter. Migrasi hanya mengelola index dengan awalan ini atau dengan nama yang dideklarasikan di model, jadi index yang kamu buat sendiri tidak akan disentuh.
- Menyisipkan nilai duplikat ke index unique akan gagal dengan integrity error dari driver. Nilai `NULL` tidak pernah dianggap bentrok, jadi beberapa baris boleh punya `email = NULL`.
- Kolom JSON tidak bisa di-index dengan cara yang sama di semua database (MySQL menolaknya), jadi index pada kolom JSON sudah ditolak saat model didefinisikan.

---

## Membuat, menyimpan, dan menghapus {#creating-saving-and-deleting}

| Pemanggilan | Yang dilakukan | SQL |
|---|---|---|
| `await Article.create(title="Hi")` | membuat dan menyimpan object, lalu mengembalikannya beserta `id`-nya | `INSERT` |
| `article = Article(title="Hi")` | membuat object di memori saja; nama yang tidak dikenal memunculkan `TypeError` | tidak ada |
| `await article.save()` | menyisipkan object baru, atau mengubah kolom yang berubah pada object yang sudah dimuat | `INSERT` atau `UPDATE`, atau tidak ada sama sekali |
| `await article.delete()` | menghapus barisnya (di model [`SoftDeletes`](#soft-deletes), barisnya di-soft delete) | `DELETE` |

```python
article = Article(title="Draft")
await article.save()          # INSERT; article.id is set

article.title = "Final"
await article.save()          # UPDATE articles SET title = ? WHERE id = ?
await article.save()          # nothing changed: no SQL

await article.delete()        # DELETE FROM articles WHERE id = ?
```

- `save()` dan `delete()` mengembalikan apakah ada SQL yang dijalankan.
- Baris yang primary key-nya kamu isi sendiri juga disisipkan: `await Country.create(code="ID", ...)`. Setelah `delete()`, `save()` menyisipkan barisnya lagi.
- `save()` dan `delete()` menerima `engine=` untuk memakai engine selain engine default.

### Melacak perubahan {#tracking-changes}

Setiap object mengingat nilai-nilainya saat dimuat atau terakhir disimpan, dan `save()` hanya mengirim yang berubah:

```python
article.title = "New title"
article.is_dirty              # True
article.get_dirty_changes()   # {'title': 'New title'}
article.discard_changes()     # back to the loaded values; is_dirty is False again
```

Perubahan di dalam nilai `JSONField` (`article.meta["key"] = 1`) dan perubahan tipe (`26` menjadi `"26"`) juga terhitung sebagai perubahan.

### Banyak baris sekaligus {#many-rows-at-once}

`Model.bulk_create()`, `Model.bulk_update()`, serta `update()` / `delete()` pada sebuah query menulis banyak baris hanya dengan beberapa perintah. Lihat [Penulisan massal](query-builder.md#bulk-writes).

### Dari dictionary {#from-a-dictionary}

`Article.hydrate({"id": 10, "title": "Hello"})` membuat object dari baris yang sudah kamu punya, seolah-olah object itu baru dimuat, tanpa menjalankan SQL.

---

## Hook siklus hidup {#lifecycle-hooks}

Definisikan method-method berikut di sebuah model untuk menjalankan kode sebelum dan sesudah operasi tulisnya. Method ini tidak menerima argumen, dan boleh berupa method biasa atau `async`:

| Hook | Kapan dijalankan |
|---|---|
| `before_save` / `after_save` | sebelum dan sesudah setiap `save()` dan `create()`: insert maupun update |
| `before_create` / `after_create` | sebelum dan sesudah `INSERT` (di dalam hook save) |
| `before_update` / `after_update` | sebelum dan sesudah `UPDATE` untuk baris yang berubah (di dalam hook save) |
| `before_delete` / `after_delete` | sebelum dan sesudah `delete()`, termasuk soft delete dan `force_delete()` |
| `before_restore` / `after_restore` | sebelum dan sesudah `restore()` untuk baris yang di-soft delete |

```python
from datetime import datetime, timezone

class Article(Model):
    title = StringField(nullable=False)
    slug = StringField()
    updated_at = DateTimeField()

    def before_save(self):
        self.slug = slugify(self.title)  # values set here are written with the row
        self.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

    async def after_create(self):
        await AuditLog.create(action="created", article_id=self.id)

    def before_delete(self):
        if self.title == "Home":
            raise PermissionError("the home page cannot be deleted")  # stops the delete
```

- Urutannya saat insert adalah `before_save`, `before_create`, `INSERT`, `after_create`, `after_save`, dan saat update `before_save`, `before_update`, `UPDATE`, `after_update`, `after_save`.
- `save()` pada object yang tidak berubah hanya menjalankan `before_save`. Kalau hook itu mengubah sebuah field, perubahannya ditulis dan hook update ikut dijalankan.
- **Exception di dalam hook menghentikan operasinya.** Kalau sebuah model mendefinisikan hook `after_*`, operasi tulis beserta hook-hooknya dijalankan dalam satu transaksi (sebuah savepoint kalau sudah ada transaksi yang berjalan), jadi exception di `after_create` juga me-rollback `INSERT`-nya dan mengembalikan object ke keadaannya sebelum `save()`. Model yang hanya punya hook `before_*` tidak butuh transaksi.
- `UnitOfWork.commit()` menjalankan hook setiap object yang ditulisnya, di dalam transaksinya sendiri.
- `bulk_create()`, `bulk_update()`, `query.update()`, dan `query.delete()` tidak menjalankan hook apa pun.

## Soft delete {#soft-deletes}

Warisi `SoftDeletes`, bukan `Model`, kalau baris yang dihapus ingin tetap disimpan, seperti `SoftDeletes` di Laravel. Model itu mendapat kolom `deleted_at` (`DateTimeField`) yang nullable, yang dibuat paling akhir oleh migrasi:

```python
from lunarphase import SoftDeletes

class Post(SoftDeletes):
    title = StringField(nullable=False)

await post.delete()                  # UPDATE posts SET deleted_at = <now, UTC> WHERE id = ?
post.trashed                         # True
await Post.all()                     # leaves deleted rows out: ... WHERE posts.deleted_at IS NULL
await Post.with_trashed().all()      # every row
await Post.only_trashed().count()    # deleted rows only
await post.restore()                 # deleted_at = NULL again
await post.force_delete()            # DELETE FROM posts WHERE id = ?
```

- Setiap query pada model itu tidak mengikutkan baris yang dihapus: `all()`, `first()`, `count()`, `exists()`, aggregate, `values()`, `paginate()`, subquery, dan relasi. `with_trashed()` dan `only_trashed()` bisa dipakai di query apa pun: `Post.where(...).with_trashed()`. Kondisinya ditambahkan dengan `AND` setelah kondisi-kondisimu (jadi `or_where()` tidak bisa menjangkau baris yang dihapus) dan menyebut nama tabelnya, jadi join dengan tabel lain yang juga memakai soft delete tetap berjalan dengan benar.
- `query.delete()` melakukan soft delete pada baris yang cocok, `query.force_delete()` benar-benar menghapusnya, dan `query.restore()` memulihkan baris terhapus yang cocok. `query.update()` hanya mengubah baris yang tidak dihapus, kecuali kalau `with_trashed()` dipakai.
- `delete()` dan `restore()` hanya menulis `deleted_at`; perubahan lain yang belum disimpan tetap belum tersimpan. `deleted_at` berisi waktu UTC saat itu, tanpa zona waktu dan tanpa mikrodetik.
- Relasi `HasMany` ke model yang memakai soft delete melewati baris-baris yang dihapus, dan relasi `BelongsTo` ke baris yang dihapus bernilai `None`.
- `Model.raw()` menjalankan SQL-mu apa adanya, dan query atas sebuah CTE (`from_cte()`) membaca baris-baris yang dipilih oleh query milik CTE itu sendiri.
- Index unique juga mencakup baris yang dihapus, jadi baris baru tidak bisa memakai ulang nilai dari baris yang sudah dihapus.
- Untuk membuat index pada kolom itu, definisikan ulang kolomnya: `deleted_at = DateTimeField(index=True)`.

## Base model abstrak {#abstract-base-models}

Base class dengan `__abstract__ = True` tidak punya tabel; field-fieldnya disalin ke setiap subclass. Base abstrak tidak mendapat `id` otomatis, jadi subclass bisa mendeklarasikan primary key-nya sendiri:

```python
class Timestamped(Model):
    __abstract__ = True
    created_at = DateTimeField()

class Tag(Timestamped):
    code = StringField(primary_key=True)  # the only primary key
```

## Kondisi {#conditions}

Field yang dipakai pada **class** membangun kondisi untuk query: `Article.title == "Hi"`, `Article.views >= 50`, `Article.title.ilike("%orm%")`, `Article.id.in_([1, 2])`. Field ini tidak membandingkan apa pun di Python; ia menggambarkan klausa `WHERE`. Semua operatornya tercantum di [Query](query-builder.md#filtering).

---

## Schema Pydantic (`to_pydantic()`) {#pydantic-schemas-to_pydantic}

Buat model Pydantic v2 dari field-field sebuah model, untuk body request dan respons API. Instal extra-nya dulu: `pip install "lunarphase-orm[pydantic]"` (extra `fastapi` sudah menyertakannya).

```python
class Author(Model):
    name = StringField(nullable=False)
    email = StringField()
    age = IntegerField(default=18)
    tags = JSONField(default=[])

AuthorOut = Author.to_pydantic()               # "read": every field, for responses
AuthorIn = Author.to_pydantic("create")        # request body for creating; no auto-increment id
AuthorPatch = Author.to_pydantic("update")     # request body for partial updates

# Create from a validated body
body = AuthorIn.model_validate({"name": "Ada", "tags": ["admin"]})
author = await Author.create(**body.model_dump())

# Responses validate model objects directly (from_attributes)
out = AuthorOut.model_validate(author)
print(out.model_dump_json())

# Partial update: only the fields the client sent
patch = AuthorPatch.model_validate({"email": "ada@example.com"})
for key, value in patch.model_dump(exclude_unset=True).items():
    setattr(author, key, value)
await author.save()
```

| Mode | Field | Kegunaan |
|---|---|---|
| `"read"` (default) | semua field; primary key wajib ada | respons, `response_model` di FastAPI |
| `"create"` | primary key auto-increment tidak disertakan; natural key (`StringField(primary_key=True)`) tetap wajib | body request yang membuat baris |
| `"update"` | primary key tidak disertakan; setiap field boleh tidak dikirim; `null` hanya untuk field yang nullable | body PATCH, dengan `model_dump(exclude_unset=True)` |

- Tipe: `IntegerField` / `PrimaryKeyField` → `int`, `StringField` → `str`, `FloatField` → `float`, `BooleanField` → `bool`, `DateTimeField` → `datetime`, `JSONField` → nilai JSON apa pun. Field yang nullable menjadi `Optional`.
- Nilai default ikut terbawa. Default berupa callable dan container (`default=[]`) menghasilkan nilai baru di setiap validasi, sama seperti pada object model.
- Kolom `StringField` bertipe `VARCHAR(255)`, jadi schema-nya menolak string yang lebih panjang, yang memang juga akan ditolak oleh MySQL dan PostgreSQL.
- `include=` / `exclude=` memilih field: `Author.to_pydantic(name="AuthorPublic", include=["id", "name"])`. Isi `name=` kalau kamu membuat lebih dari satu schema per mode, supaya nama-nama di dokumen OpenAPI-mu tetap unik. Nama default-nya `Author`, `AuthorCreate`, dan `AuthorUpdate`.
- Relasi (`HasMany`, `BelongsTo`, ...) tidak disertakan.
- Di model `SoftDeletes`, `deleted_at` hanya muncul di schema `"read"`, kecuali kamu menyebutkannya di `include=`, jadi client tidak bisa menghapus atau memulihkan baris dengan mengirimkan field itu.
- Memanggil `to_pydantic()` lagi dengan argumen yang sama mengembalikan class yang sama.
