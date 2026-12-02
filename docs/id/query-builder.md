# Query

Panduan ini membahas semua cara membaca dan mengubah baris dengan query: menyaring, mengurutkan, halaman, aggregate, penulisan massal, join, subquery, SQL mentah, operasi himpunan, common table expression, dan JSON path.

!!! tip "Baru mengenal LunarPhaseORM?"

    [Bab 4](tutorial/04-finding-data.md) di tutorial memperkenalkan query selangkah demi selangkah.

Contoh-contoh di halaman ini memakai model berikut:

```python
from lunarphase import IntegerField, Model, StringField

class User(Model):
    name = StringField()
    email = StringField()
    age = IntegerField()
```

---

## Memulai dan menjalankan query {#starting-and-running-a-query}

Query dimulai dari model dan baru dijalankan ketika kamu meng-`await` salah satu method eksekusinya:

```python
adults = User.where(User.age >= 18)                     # nothing runs yet
oldest = await adults.order_by("age", "desc").first()   # runs one SELECT
everyone = await adults.all()                            # `adults` is unchanged: still all adults
```

- `User.query()` memulai query atas semua baris; `User.where(...)`, `User.select(...)`, `User.order_by(...)`, dan `User.with_relations(...)` memulai query yang sudah berisi bagian tersebut. `await User.all()` dan `await User.first()` adalah jalan pintasnya.
- **Query bersifat immutable.** Setiap method mengembalikan query baru, jadi query dasar bisa dipakai ulang dengan aman.
- **Input divalidasi.** Nama kolom, arah urutan, jenis join, dan nilai `limit` / `offset` diperiksa (`ValueError` / `TypeError` untuk input yang tidak valid), jadi semuanya tidak bisa dipakai untuk SQL injection. Nilai selalu dikirim sebagai parameter terpisah (bound parameter).

### Method eksekusi {#execution-methods}

| Method | Mengembalikan | Keterangan |
|---|---|---|
| `.all()` | `List[User]` | semua baris yang cocok, sebagai object |
| `.first()` | `Optional[User]` | baris pertama yang cocok, atau `None` |
| `.count()` | `int` | jumlah baris yang cocok (`SELECT COUNT(*)`) |
| `.exists()` | `bool` | apakah setidaknya ada satu baris yang cocok |
| `.paginate(page, per_page)` | `(items, total, pages)` | baris-baris di satu halaman, jumlah baris yang cocok, jumlah halaman |
| `.values(*columns)` | `List[dict]` | dictionary biasa, untuk aggregate dan query yang dikelompokkan |
| `.sum(col)`, `.avg(col)`, `.min(col)`, `.max(col)` | sebuah nilai | satu aggregate atas baris-baris yang cocok (`None` kalau tidak ada baris) |
| `.update(**values)` | `int` | `UPDATE` baris-baris yang cocok; mengembalikan jumlah baris yang cocok |
| `.delete()` | `int` | `DELETE` baris-baris yang cocok; mengembalikan jumlah baris yang terhapus |

---

## Menyaring {#filtering}

`where()` menerima kondisi yang ditulis dengan field model, serta keyword argument untuk perbandingan "sama dengan":

```python
await User.where(User.age >= 18).all()                       # a condition
await User.where(User.age >= 18, User.name != "Admin").all() # several: all must hold (AND)
await User.where(name="Alice", age=25).all()                  # keywords: equality
await User.where(id__in=[1, 2, 3, 4]).all()                   # keyword with __in
```

### Operator {#operators}

| Kondisi | SQL |
|---|---|
| `User.age == 18`, `!=`, `<`, `<=`, `>`, `>=` | `=`, `!=`, `<`, `<=`, `>`, `>=` |
| `User.age.between(18, 65)` | `BETWEEN 18 AND 65` (kedua ujungnya termasuk) |
| `User.id.in_([1, 2])`, `User.id.not_in([...])` | `IN (...)`, `NOT IN (...)` |
| `User.email == None`, `User.email.is_null()` | `IS NULL` |
| `User.email != None`, `User.email.is_not_null()` | `IS NOT NULL` |
| `User.name.like("ad%")`, `.not_like(...)` | `LIKE`, dengan aturan huruf besar-kecil milik database |
| `User.name.ilike("ad%")`, `.not_ilike(...)` | `LIKE` yang tidak membedakan huruf besar-kecil, sama di semua database |
| `User.email.lower() == "ada@example.com"`, `.upper()` | membandingkan dalam huruf kecil / huruf besar |
| `Order.shipped_at > Order.created_at` | membandingkan dua kolom |
| `Order.total * 2 > 100` | aritmetika ([di bawah](#arithmetic)) |

- `where(email=None)`, `User.email == None`, dan `User.email.is_null()` semuanya di-compile menjadi `IS NULL`.
- `in_([])` yang kosong tidak cocok dengan apa pun (di-compile menjadi `1 = 0`, yang valid di semua database); `not_in([])` cocok dengan semuanya.
- Di pola `like()`, `%` cocok dengan teks apa saja dan `_` dengan satu karakter.

### AND, OR, NOT {#and-or-not}

Kondisi digabungkan dengan `&` (AND), `|` (OR), dan `~` (NOT). `and` / `or` / `not` bawaan Python tidak bisa di-overload, jadi ketiganya memunculkan `TypeError` kalau dipakai pada kondisi. Bungkus setiap perbandingan dengan tanda kurung, karena `&` dan `|` mengikat lebih kuat daripada `==` / `>`:

```python
from lunarphase import and_, or_, not_

# WHERE users.age >= ? AND (users.role = ? OR users.vip = ?)
users = await User.where(User.age >= 18).where((User.role == "admin") | (User.vip == True)).all()

# WHERE NOT (users.country = ?)
users = await User.where(~(User.country == "ID")).all()

# Functional style, handy when conditions are built dynamically
users = await User.where(or_(*[User.name == n for n in names])).all()

# or_where(): (everything so far) OR (new conditions)
users = await User.where(role="admin").or_where(vip=True).all()
```

### Mencocokkan teks dan huruf besar-kecil {#text-matching-and-case}

```python
User.name.like("ad%")                        # the database's own case rules
User.name.ilike("ad%")                       # case-insensitive on every database
User.name.like("Ad%", case_sensitive=True)   # case-sensitive on every database
User.name.not_ilike("%test%")
User.email.lower() == "ada@example.com"      # case-insensitive equality
User.code.upper().in_(["AB", "CD"])
```

`like()` / `not_like()` tanpa `case_sensitive` mengikuti database: tidak membedakan huruf besar-kecil di SQLite (untuk huruf ASCII) dan di collation default MySQL, tapi membedakannya di PostgreSQL. `ilike()` dan `case_sensitive=True/False` memberi hasil yang sama di mana pun, dan di dalamnya `\` meng-escape `%` atau `_` di semua database (`ilike("100\\%")`). Bandingkan `lower()` dengan nilai berhuruf kecil. Lihat [Perbedaan antar database](database-differences.md).

### Aritmetika {#arithmetic}

`+`, `-`, `*`, dan `/` bisa dipakai pada kolom, nilai, dan ekspresi lain, di kondisi, pengurutan, `select()`, dan `update()`. `/` adalah pembagian sungguhan (true division) di semua database (`7 / 2` hasilnya `3.5`, sama seperti di Python), dan pembagian dengan nol menghasilkan `NULL`, bukan error.

### Kondisi mentah {#raw-conditions}

`Raw` menyisipkan teks SQL persis seperti yang ditulis, sementara nilainya dikirim terpisah sebagai parameter:

```python
from lunarphase import Raw

users = await User.where(Raw("lower(email) = ?", email.lower())).all()
```

Teks SQL mentah tidak pernah di-escape. Berikan nilai hanya lewat parameter, jangan pernah dengan memformatnya ke dalam string.

---

## Mengurutkan {#sorting}

```python
# ORDER BY age DESC, name ASC
users = await User.where(User.age >= 18).order_by("age", "desc").order_by("name").all()

# Expressions: case-insensitive name order, a computed value
users = await User.query().order_by(User.name.lower()).all()
items = await Item.query().order_by(Item.price / Item.weight, "desc").all()

# NULLs first or last, the same on every database
users = await User.query().order_by("last_login", "desc", nulls="last").all()
```

- `order_by(field, direction="asc", nulls=None)` menerima nama kolom, field, aggregate, JSON path, atau ekspresi. Arahnya `"asc"` atau `"desc"`.
- Tanpa `nulls`, setiap database memakai aturannya sendiri: SQLite dan MySQL menaruh NULL di depan pada urutan naik (ascending), sedangkan PostgreSQL menaruhnya di belakang.
- Tanpa `order_by()`, urutan baris ditentukan oleh database.

## Limit, offset, dan halaman {#limits-offsets-and-pages}

```python
# LIMIT 10 OFFSET 20
users = await User.where(User.age >= 18).order_by("id").limit(10).offset(20).all()

# Page 2, 10 per page
items, total, pages = await User.where(User.age >= 18).order_by("id").paginate(page=2, per_page=10)
print(f"Page 2 of {pages} ({total} users)")
```

- `paginate()` menjalankan satu `COUNT(*)` dan satu `SELECT`. Halaman dimulai dari 1; `per_page` default-nya 15.
- Urutkan dulu sebelum membagi ke halaman, supaya setiap baris muncul tepat di satu halaman.
- `offset()` tanpa `limit()` bisa dipakai di semua database.

## Memilih kolom {#selecting-columns}

```python
users = await User.select("id", "name").all()   # SELECT id, name FROM users
```

Kolom yang tidak dipilih bernilai `None` di object, dan menyimpan object itu tidak mengubah kolom tersebut. Untuk dictionary biasa, pakai `values("id", "name")`.

## Join {#joins}

```python
# SELECT posts.* FROM posts INNER JOIN users ON posts.user_id = users.id WHERE users.active = ?
posts = await Post.query().join(User, on=Post.user_id == User.id).where(User.active == True).all()
```

`join(target, on, join_type="INNER")`: `on` berupa kondisi (disarankan) atau string SQL mentah yang disisipkan apa adanya, jadi jangan pernah menyusunnya dari input pengguna. `join_type` bisa `"inner"`, `"left"`, `"right"`, `"full"`, atau `"cross"`. Baris-barisnya menjadi object dari model milik query tersebut.

## Memuat relasi {#loading-relations}

`with_relations("posts", "posts.comments")` memuat relasi bersamaan dengan baris-barisnya. Lihat [Relasi](relations-and-batching.md#loading-in-advance-with_relations).

---

## Aggregate dan pengelompokan {#aggregates-and-grouping}

```python
from lunarphase import Avg, Count, Max, Min, Sum

# One value
revenue = await Order.where(status="paid").sum(Order.total)

# Grouped rows as dicts: values() instead of all()
rows = await (
    Order.query()
    .select(Order.customer_id, Sum(Order.total).as_("spent"), Count())
    .where(status="paid")
    .group_by(Order.customer_id)
    .having(Sum(Order.total) > 100)
    .order_by("spent", "desc")
    .values()
)
# [{"customer_id": 7, "spent": 250.0, "count": 3}, ...]

# DISTINCT
cities = await User.query().select("city").distinct().values()
```

Aggregate dipilih sebagai `FUNC(column) AS alias`, jadi key di hasilnya sama persis di semua database. Alias default-nya `func_column` (`sum_total`; `count` untuk `Count()`); ganti dengan `.as_("name")`. `Count(column, distinct=True)` menghitung nilai yang berbeda saja. Dengan `group_by()` atau `distinct()`, `.count()` menghitung baris hasil (kelompok), bukan baris tabel.

Hasilnya punya tipe Python yang sama di semua database, baik di `values()` maupun di `sum()` / `avg()` / `min()` / `max()`:

| Aggregate | Hasil |
|---|---|
| `Count()` | `int` |
| `Avg(column)` | `float`, dengan presisi penuh (kalau tidak, MySQL membulatkannya ke 4 desimal) |
| `Sum(column)` | `int` untuk kolom integer, `float` untuk kolom float |
| `Min` / `Max` | tipe kolomnya (`datetime`, `bool`, ...) |
| `Sum` / `Min` / `Max` atas JSON path | `int` untuk bilangan bulat, selain itu `float` |

`values()` mengonversi kolom model dengan cara yang sama seperti pada object: nilai `DateTimeField` menjadi `datetime` (bukan teks di SQLite), nilai `BooleanField` menjadi `bool` (bukan `0` / `1`), dan nilai `JSONField` di-decode.

---

## Penulisan massal {#bulk-writes}

```python
# Multi-row INSERT in one transaction; accepts objects or dicts
users = await User.bulk_create([{"name": "Ada"}, {"name": "Bob"}], batch_size=500)

# Save the changed columns of many loaded objects with batched UPDATEs
for user in users:
    user.score += 10
await User.bulk_update(users)   # returns how many objects had changes

# UPDATE ... WHERE ...; returns the number of matching rows
await Post.where(Post.author_id == 7).update(published=True)
await Post.where(Post.id == 1).update(views=Post.views + 1)   # atomic increment

# DELETE ... WHERE ...; returns the number of deleted rows
await Session.where(Session.expires_at < now).delete()
```

- `bulk_create()` mengisi primary key yang dibuat database di PostgreSQL dan SQLite 3.35+ (SQLite versi lama menyisipkan baris satu per satu). MySQL tidak bisa mengembalikannya, jadi object-objectnya tetap bernilai `None`; muat ulang object itu sebelum memanggil `save()` atau `delete()` padanya.
- `bulk_update()` mengelompokkan object yang perubahannya menyentuh kolom yang sama: satu `executemany` di SQLite dan PostgreSQL, dan perintah `UPDATE ... CASE` berisi paling banyak 200 baris di MySQL. Semuanya berjalan dalam satu transaksi; kalau gagal, object-objectnya tetap membawa perubahan yang belum tersimpan. Object yang tidak berubah dilewati, object yang primary key-nya berubah di-update tersendiri, dan hook model tidak dijalankan. Untuk 1000 baris, cara ini sekitar 7× lebih cepat daripada memanggil `save()` pada masing-masing object ([BENCHMARK.md](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/BENCHMARK.md)).
- `update()` / `delete()` tidak memperbarui object yang sudah dimuat di memori, dan tidak bisa digabung dengan `join()`, `group_by()`, `order_by()`, `limit()`, atau `offset()`.

---

## Subquery dan SQL mentah {#subqueries-and-raw-sql}

```python
# WHERE users.id IN (SELECT orders.user_id FROM orders WHERE orders.total > ?)
big_spenders = Order.query().select(Order.user_id).where(Order.total > 1000)
users = await User.where(User.id.in_(big_spenders)).all()

# Your own SQL, returned as model objects
users = await User.raw("SELECT * FROM users WHERE created_at > ? ORDER BY id", [since])
```

- Query yang dipakai di dalam `in_()` menjadi subquery.
- `Model.raw(sql, params)` menjalankan SQL-mu tanpa diubah dan membuat object dari baris-barisnya. Pakai placeholder `?` untuk database apa pun.
- Untuk SQL yang tidak mengembalikan baris model, pakai engine secara langsung: `engine.fetch_all()`, `engine.execute()` ([Terhubung ke database](getting-started.md#run-sql-yourself)).

## Operasi himpunan (UNION, INTERSECT, EXCEPT) {#set-operations-union-intersect-except}

```python
paris = User.where(city="Paris")
adults = User.where(User.age >= 18)

users = await paris.union(adults).order_by("name").limit(20).all()   # duplicates removed
users = await paris.union_all(adults).all()                          # duplicates kept
users = await paris.intersect(adults).all()
users = await paris.except_(adults).all()
total = await paris.union(adults).count()
```

- Operator diterapkan secara ketat **dari kiri ke kanan** di semua database (`a.union(b).intersect(c)` berarti `(a UNION b) INTERSECT c`). SQLite dan PostgreSQL/MySQL tidak sepakat soal prioritas operator, jadi sisi kiri dibungkus dalam subquery setiap kali operatornya berganti.
- `order_by()` pada query gabungan menerima nama kolom hasil (`"name"` atau `User.name`), bukan nama yang diawali nama tabel.
- Setiap anggota boleh punya `order_by()` / `limit()` sendiri (misalnya "3 yang terbaru dari setiap kelompok"); anggota seperti itu otomatis dibungkus sebagai subquery.
- Baris-barisnya menjadi object dari model milik query pertama. Pakai `.values()` untuk mendapatkan dict, dan query gabungan juga bisa dipakai sebagai subquery (`User.id.in_(...)`).
- MySQL mendukung `INTERSECT` dan `EXCEPT` mulai versi 8.0.31.
- PostgreSQL: `UNION` / `INTERSECT` / `EXCEPT` (dan `DISTINCT`) membutuhkan kolom yang bisa dibandingkan. Migrasi membuat `JSONField` sebagai `JSONB`, yang bisa dibandingkan. Tabel lama yang kolomnya masih bertipe `json` perlu `ALTER TABLE t ALTER COLUMN c TYPE jsonb USING c::jsonb`, atau pakai `union_all()`.

## Common table expression (WITH) {#common-table-expressions-with}

```python
# A named subquery, read like a table. It is aliased as the model's table,
# so model fields keep working in conditions.
adults = User.where(User.age >= 18).cte("adults")
users = await User.query().from_cte(adults).where(User.city == "Paris").all()

# Join a CTE and use its columns via .c
users = await User.query().join(adults, on=adults.c.id == User.id).all()

# As a subquery
users = await User.where(User.id.in_(adults.select("id"))).all()
```

### CTE rekursif (pohon, hierarki) {#recursive-ctes-trees-hierarchies}

```python
# Every category below "electronics", at any depth
root = await Category.where(name="electronics").first()
tree = Category.where(Category.id == root.id).cte("tree", recursive=True)
tree = tree.union_all(Category.query().join(tree, on=Category.parent_id == tree.c.id))

subtree = await Category.query().from_cte(tree).all()
```

`from_cte()` dan `join(cte)` otomatis menambahkan CTE ke klausa `WITH` milik query; pakai `.with_cte(cte)` kalau sebuah CTE hanya dirujuk di tempat lain, misalnya di dalam kondisi.

## JSON path {#json-paths}

Tulis key atau posisi dalam kurung siku setelah sebuah `JSONField` untuk menyaring berdasarkan nilai di dalam dokumen JSON-nya:

```python
attrs = Product.attrs

await Product.where(attrs["color"] == "red").all()
await Product.where(attrs["dims"]["w"] > 100).all()          # nested keys
await Product.where(attrs["tags"][0] == "sale").all()        # array index
await Product.where(attrs["price"].between(10, 50)).all()
await Product.where(attrs["color"].in_(["red", "blue"])).all()
await Product.where(attrs["name"].like("lamp%")).all()
await Product.where(attrs["discount"] == None).all()         # missing key or JSON null

# Select, order, group and aggregate; values() returns decoded Python values
rows = await (
    Product.query()
    .group_by(attrs["color"])
    .order_by(attrs["color"])
    .values(attrs["color"].as_("color"), Count(), Sum(attrs["price"]).as_("total"))
)
```

- Perbandingan mengikuti tipe JSON di semua database: angka dibandingkan sebagai angka (`120.5 > 25`), string sebagai string, dan `True` cocok dengan JSON `true`.
- JSON `null` berperilaku persis seperti SQL `NULL` (dan seperti key yang tidak ada) di semua database. Perbandingan dengannya hasilnya tidak diketahui (unknown), ia masuk ke kelompok yang sama dengan key yang tidak ada, dan diurutkan di posisi tempat database menaruh NULL.
- Key di path boleh berisi huruf, angka, `_`, dan `-`; indeks array berupa bilangan bulat yang tidak negatif.
- `like()` mencocokkan teks dari nilainya. `like()` biasa tidak membedakan huruf besar-kecil di SQLite, tapi membedakannya di PostgreSQL dan MySQL (di sana teks JSON memakai collation biner); pakai `ilike()` atau `case_sensitive=` untuk satu aturan yang sama di semua database. `lower()` / `upper()` juga berlaku pada teks tersebut.
- Di-compile menjadi `json_extract` (SQLite), `jsonb #>` (PostgreSQL), dan `JSON_EXTRACT` (MySQL). `Sum` / `Avg` / `Min` / `Max` atas JSON path meng-aggregate angka (PostgreSQL menolak nilai lain).
