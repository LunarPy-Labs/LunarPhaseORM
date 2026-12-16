# Transaksi dan Unit of Work

**Transaksi** membuat beberapa perintah berhasil atau gagal bersama-sama. **Unit of Work** melangkah lebih jauh: ia melacak object yang kamu muat dan ubah, lalu menyimpan setiap perubahan dalam satu transaksi di akhir. Panduan ini membahas keduanya, termasuk savepoint, task yang berjalan bersamaan, dan kegagalan.

!!! tip "Baru mengenal LunarPhaseORM?"

    [Bab 7](tutorial/07-transactions.md) di tutorial memperkenalkan transaksi dan Unit of Work lewat contoh yang dikerjakan langkah demi langkah.

---

## Transaksi {#transactions}

```python
async with engine.transaction():
    await alice.save()
    await bob.save()   # both rows are written, or neither
```

- **Commit:** ketika blok selesai dengan normal, transaksinya di-commit.
- **Rollback:** ketika sebuah exception keluar dari blok, transaksinya di-rollback dan exception-nya diteruskan, jadi kodemu tetap melihatnya. Kalau exception ditangkap **di dalam** blok, blok itu selesai dengan normal, dan semuanya di-commit.
- **Satu koneksi:** setiap perintah di dalam blok berjalan di koneksi yang sama, yang disediakan khusus untuk blok itu. Method model (`save()`, `create()`, query) menemukan koneksi itu sendiri.
- `engine` adalah engine dari `create_engine()`; `get_engine()` mengembalikannya dari mana saja.

!!! note "MySQL dan DDL"

    MySQL meng-commit perintah `CREATE`, `ALTER`, dan `DROP` secara implisit, jadi perintah-perintah itu tidak bisa di-rollback.

### Transaksi bersarang (savepoint) {#nested-transactions-savepoints}

`transaction()` di dalam transaksi lain menjadi **savepoint**. Kalau blok di dalam memunculkan exception, hanya perubahan blok itu sendiri yang di-rollback; ketika kamu menangkap exception-nya, transaksi luar tetap berjalan dan masih bisa di-commit:

```python
async with engine.transaction():
    order = await Order.create(total=120)
    try:
        async with engine.transaction():  # SAVEPOINT
            await Coupon.create(code="WELCOME", order_id=order.id)
    except IntegrityError:  # e.g. the coupon code is already taken
        pass  # ROLLBACK TO SAVEPOINT: only the coupon is gone
    await Payment.create(order_id=order.id)
# COMMIT: the order and the payment are saved
```

- Ini juga berlaku di PostgreSQL, yang biasanya menolak semua perintah berikutnya dalam sebuah transaksi setelah ada satu perintah yang gagal.
- Savepoint bisa bersarang sedalam apa pun, dan transaksi luar tetap yang menentukan: kalau transaksi luar di-rollback, semua yang ada di dalamnya ikut di-rollback.
- `bulk_create()` dan `UnitOfWork.commit()` memakai savepoint ketika berjalan di dalam transaksi, jadi kalau gagal, tidak ada baris yang tertinggal setengah jadi.
- Isi `savepoint=False` supaya blok di dalam ikut bergabung ke transaksi luar, sehingga perintah `SAVEPOINT` dan `RELEASE` tidak perlu dikirim; akibatnya, perubahan blok di dalam tetap ada ketika exception-nya ditangkap.

### Task yang berjalan bersamaan {#concurrent-tasks}

Task yang dimulai di dalam sebuah transaksi (misalnya dengan `asyncio.gather`) ikut memakai transaksi itu, dan blok-blok bersarang milik task-task itu juga memakai savepoint-nya bersama-sama. Kalau sebuah blok bersarang gagal setelah task lain menulis di dalamnya, atau selagi blok bersarang milik task lain masih terbuka, rollback ke savepoint itu akan ikut membatalkan pekerjaan task lain tersebut. Karena itu, LunarPhaseORM me-rollback **seluruh** transaksi dan memunculkan `RuntimeError` ketika blok luar berakhir, jadi tidak ada pekerjaan task yang hilang diam-diam.

Hanya SQLite yang menjalankan perintah dari beberapa task di satu koneksi; asyncpg dan aiomysql hanya mengizinkan satu perintah dalam satu waktu per koneksi.

---

## Unit of Work {#the-unit-of-work}

```python
from lunarphase import UnitOfWork

async with UnitOfWork().begin() as uow:
    drafts = await Post.where(published=False).all()
    for post in drafts:
        post.published = True                  # no save(): tracked
    uow.register_new(Post(title="Hello", author_id=1))
# end of the block: one transaction with every change
```

Di dalam `async with UnitOfWork().begin():`

1. **Pelacakan:** object yang dikembalikan query akan dilacak, dan yang berubah disimpan ketika blok berakhir.
2. **Identity map:** sebuah baris selalu menjadi object Python yang sama ([lihat di bawah](#identity-map)).
3. **Satu commit:** setiap `INSERT`, `UPDATE`, dan `DELETE` dijalankan dalam satu transaksi ketika blok berakhir.

`UnitOfWork()` memakai engine default; `UnitOfWork(engine)` memakai engine lain.

### Mendaftarkan object {#registering-objects}

Object yang tidak kamu muat di dalam blok tidak dilacak. Daftarkan object-object itu:

| Method | Saat commit |
|---|---|
| `uow.register_new(obj)` | `INSERT` |
| `uow.register_dirty(obj)` | `UPDATE` untuk kolom-kolomnya yang berubah (untuk object yang dimuat sebelum blok) |
| `uow.register_deleted(obj)` | `DELETE` |

### Identity map {#identity-map}

Di dalam blok, beberapa query yang mengambil baris yang sama mengembalikan object Python yang persis sama:

```python
async with UnitOfWork().begin():
    user1 = await User.where(id=1).first()
    user2 = await User.where(User.name == user1.name).first()
    assert user1 is user2   # one object per row inside the Unit of Work
```

Di luar Unit of Work, setiap query mengembalikan object baru.

### Commit {#commits}

`commit()` dijalankan ketika blok selesai dengan normal. Kamu juga bisa memanggil `await uow.commit()` sendiri.

- **Atomik:** setiap `INSERT`, `UPDATE`, dan `DELETE` dijalankan di dalam satu transaksi database, sesuai urutan object-objectnya didaftarkan. Kalau ada perintah yang gagal:
    - transaksi database-nya di-rollback, jadi tidak ada penulisan setengah jadi yang tersisa;
    - object di memori dikembalikan ke keadaannya sebelum commit (`id` yang diberikan ke object baru kembali menjadi `None`);
    - pendaftarannya tetap disimpan, jadi kamu bisa memperbaiki masalahnya lalu memanggil `commit()` lagi.
- **Di-batch:** object-object berurutan dari satu model yang perubahannya menyentuh kolom yang sama dikirim bersama dalam satu `UPDATE` yang di-batch (`executemany` di SQLite dan PostgreSQL, perintah `CASE` di MySQL). Urutan penulisannya tetap dijaga, dan hanya kolom yang berubah yang dikirim. Object dari model yang punya hook save atau update, atau punya `save()` sendiri, disimpan satu per satu supaya semua itu tetap berjalan. Mengubah sebuah field di 1000 baris yang sudah dimuat lalu commit butuh sekitar 4 ms di SQLite, dibandingkan sekitar 33 ms kalau memanggil `save()` untuk setiap object.
- **Gratis kalau kosong:** commit yang tidak punya apa pun untuk ditulis tidak menyentuh database.
- **Tetap melacak:** object tetap dilacak setelah `commit()` yang berhasil (dan setelah `rollback()`), jadi perubahan yang dibuat belakangan di blok yang sama akan ditulis oleh `commit()` berikutnya atau ketika blok berakhir. Object yang disisipkan oleh sebuah commit ikut dilacak sejak saat itu; object yang dihapus tidak.

### Rollback {#rollback}

Kalau sebuah exception keluar dari blok, Unit of Work melakukan rollback, lalu meneruskan exception-nya:

```python
try:
    async with UnitOfWork().begin():
        user = await User.where(id=1).first()
        user.name = "Changed"
        raise ValueError("invalid input")
except ValueError:
    pass

user.name   # the old name again: the change was reverted in memory too
```

Pendaftaran yang belum dijalankan dibuang, dan perubahan yang belum disimpan pada object yang dilacak dikembalikan (`obj.discard_changes()`).

### Penulisan yang tidak menunggu {#writes-that-do-not-wait}

`await obj.save()`, `await Model.create(...)`, `delete()`, dan `query.update()` / `.delete()` menulis **saat itu juga**, termasuk di dalam Unit of Work, dan error yang terjadi belakangan tidak membatalkannya. Supaya baris baru menjadi bagian dari satu commit milik Unit of Work, pakai `uow.register_new(obj)`, bukan `create()`; supaya beberapa penulisan langsung itu berhasil atau gagal bersama, bungkus dengan `engine.transaction()`.

---

## Di aplikasi web {#in-web-applications}

Integrasi framework web memberi setiap request HTTP Unit of Work-nya sendiri, yang di-commit sebelum respons dikirim dan di-rollback untuk respons error. Lihat [Framework web](web-frameworks.md) untuk FastAPI, Starlette, Litestar, dan Sanic.
