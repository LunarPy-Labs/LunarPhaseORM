# 7. Transaksi

!!! abstract "Di bab ini"

    - Kenapa beberapa perubahan kadang harus berhasil atau gagal bersama-sama
    - Mengelompokkan perintah menjadi satu transaksi dengan `engine.transaction()`
    - Membiarkan **Unit of Work** mengumpulkan dan menyimpan perubahanmu
    - Apa yang terjadi pada object-objectmu ketika ada yang gagal

---

## Masalahnya: perubahan yang setengah jadi

Linus keluar dari blog, dan postingannya diberikan ke Grace. Itu butuh dua langkah:

1. berikan postingan Linus ke Grace;
2. hapus Linus.

Sekarang bayangkan server mati di antara langkah 1 dan langkah 2. Postingannya sudah pindah, tapi Linus masih ada: datanya setengah jadi. Di kasus lain bisa lebih buruk: uang diambil dari satu rekening dan tidak pernah masuk ke rekening lain.

**Transaksi** menyelesaikan masalah ini. Database memperlakukan sekelompok perintah sebagai satu kesatuan: **semuanya** disimpan (**commit**), atau **tidak ada satu pun** (**rollback**). Kalau ada yang gagal di tengah jalan, database membatalkan perintah-perintah yang sudah dijalankan.

Program di bab ini adalah `transactions.py`. Mulai dari database kosong dengan `lunarphase fresh --force`. File lengkapnya ada di [akhir bab ini](#program-lengkapnya).

## `engine.transaction()`

```python
--8<-- "docs_src/tutorial/blog/transactions.py:hand_over"
```

Setiap perintah di dalam `async with engine.transaction():` termasuk dalam satu transaksi.

- Kalau blok selesai dengan normal, LunarPhaseORM melakukan **commit**.
- Kalau sebuah exception keluar dari blok, LunarPhaseORM melakukan **rollback**, lalu meneruskan exception-nya, jadi programmu tetap melihat error-nya.

`fail=True` dipakai untuk mensimulasikan server yang mati.

### Ketika gagal

```python
--8<-- "docs_src/tutorial/blog/transactions.py:failed"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt:1:7"
```

Baca SQL-nya dari atas ke bawah:

1. `BEGIN` memulai transaksi.
2. `UPDATE` memindahkan dua postingan.
3. Error terjadi sebelum penghapusan.
4. `ROLLBACK` membatalkan `UPDATE` tadi.

Setelahnya, Linus masih punya kedua postingannya dan ketiga penulis masih ada: seolah-olah tidak terjadi apa-apa.

### Ketika berhasil

```python
--8<-- "docs_src/tutorial/blog/transactions.py:succeeded"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt:8:10"
```

Kedua langkah dijalankan dan di-commit bersama-sama.

!!! tip "Transaksi di dalam transaksi"

    `transaction()` di dalam transaksi lain menjadi **savepoint**: kalau blok di dalam gagal, hanya perubahan blok itu yang dibatalkan, dan transaksi luarnya bisa berlanjut. Lihat [Nested Transactions](../unit-of-work.md#nested-transactions-savepoints).

## Unit of Work: menyimpan untukmu

Sejauh ini kamu menyimpan setiap object sendiri dengan `await obj.save()`. **Unit of Work** melakukannya untukmu: ia mengawasi object-object yang kamu muat, dan ketika blok selesai, ia menyimpan setiap perubahan dalam satu transaksi.

```python
--8<-- "docs_src/tutorial/blog/transactions.py:uow"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt:11:15"
```

- Di dalam `async with UnitOfWork().begin():`, object yang dikembalikan oleh query akan **dilacak**.
- Loop-nya mengubah `published` di dua postingan dan tidak pernah memanggil `save()`.
- Ketika blok selesai, Unit of Work menemukan object yang berubah dan menuliskannya di antara `BEGIN` dan `COMMIT`.
- Kedua postingan mengubah kolom yang sama, jadi keduanya dikirim bersama sebagai satu perintah dengan dua set nilai (`-- 2 parameter sets`), lebih cepat daripada dua `UPDATE` terpisah.

### Satu object per baris

```python
--8<-- "docs_src/tutorial/blog/transactions.py:identity"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt:16:16"
```

Di dalam Unit of Work, baris yang sama selalu memberimu object Python yang **sama**, bagaimanapun cara kamu menemukannya. Karena itu, perubahan lewat satu variabel juga terlihat lewat variabel lainnya. Ini disebut **identity map**. Di luar Unit of Work, setiap query membuat object baru.

### Ketika ada yang gagal

```python
--8<-- "docs_src/tutorial/blog/transactions.py:rollback"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt:17:19"
```

Sebuah exception keluar dari blok, jadi tidak ada yang disimpan, dan Unit of Work juga **mengembalikan object-objectnya**: `post.title` kembali ke nilai lamanya di programmu, bukan hanya di database. Object-objectmu tidak pernah mengklaim sesuatu yang tidak ada di database.

!!! note "`create()` dan `save()` tidak menunggu"

    Di dalam Unit of Work, `await Post.create(...)` dan `await post.save()` tetap langsung menulis, dan error yang terjadi belakangan tidak membatalkannya. Untuk menambahkan baris baru bersama perubahan lainnya di akhir blok, daftarkan baris itu: `uow.register_new(Post(...))` (lihat [Kesalahan umum](#kesalahan-umum)).

## Mana yang sebaiknya kupakai?

| Kamu ingin | Pakai |
|---|---|
| menyimpan satu object | `await obj.save()` |
| menjalankan beberapa perintah yang harus berhasil atau gagal bersama | `async with engine.transaction():` |
| memuat object, mengubahnya, dan menyimpan semua perubahan sekaligus | `async with UnitOfWork().begin():` |
| menangani request web | integrasi web, yang membuka satu Unit of Work per request ([bab berikutnya](08-web-api.md)) |

## Program lengkapnya

??? example "transactions.py"

    ```python title="transactions.py"
    --8<-- "docs_src/tutorial/blog/transactions.py"
    ```

```bash
lunarphase fresh --force
python transactions.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt"
```

## Kesalahan umum

??? failure "Aku menangkap exception di dalam transaksi, dan perubahannya tetap tersimpan"

    ```python
    async with engine.transaction():
        try:
            await step_one()
            await step_two()
        except Exception:
            print("failed")   # blok selesai dengan normal: COMMIT
    ```

    Transaksi hanya di-rollback ketika sebuah exception **keluar** dari blok. Letakkan `try` di luar `async with`, seperti di `transactions.py`, atau lempar ulang exception-nya dengan `raise`.

??? failure "Perubahan di dalam `UnitOfWork().begin()` tidak tersimpan"

    Hanya object yang dimuat **di dalam** blok yang dilacak. Object yang dimuat sebelum blok, atau dibuat dengan `Post(...)`, tidak dilacak; daftarkan dengan `uow.register_dirty(obj)` atau `uow.register_new(obj)`:

    ```python
    async with UnitOfWork().begin() as uow:
        uow.register_new(Post(title="Draft", author_id=1))
    ```

??? failure "Program yang lambat di dalam transaksi menghambat yang lain"

    Transaksi menahan lock di database sampai selesai. Buat transaksi sesingkat mungkin: kerjakan pekerjaan yang lambat, seperti memanggil layanan web lain, sebelum atau sesudahnya.

## Terbiasa dengan framework lain?

??? tip "Terbiasa dengan Laravel?"

    - `DB::transaction(function () { ... })` menjadi `async with engine.transaction(): ...`. Keduanya commit di akhir dan rollback ketika ada exception.
    - Eloquent tidak punya Unit of Work: setiap perubahan butuh `save()`. `UnitOfWork().begin()` adalah pilihan tambahan untuk menyimpan semua perubahan yang dilacak sekaligus.

??? tip "Terbiasa dengan Django atau SQLAlchemy?"

    - **Django:** `transaction.atomic()` menjadi `engine.transaction()`, termasuk blok bersarang yang menjadi savepoint.
    - **SQLAlchemy:** Unit of Work bekerja seperti `Session` yang dipakai dengan `session.begin()`: object yang dimuat dilacak dan di-flush saat commit, dan identity map memberi satu object per baris. Bedanya, di luar Unit of Work, object LunarPhaseORM tetap bisa menyimpan dirinya sendiri dengan `await obj.save()`.

---

**Ringkasan:** kamu mengelompokkan perintah menjadi transaksi yang commit atau rollback sebagai satu kesatuan, melihat kegagalan di-rollback lewat `engine.echo`, membiarkan Unit of Work melacak dan menyimpan perubahan dalam satu transaksi yang di-batch, melihat identity map memberi satu object per baris, dan melihat Unit of Work yang gagal mengembalikan object-objectmu.

**Berikutnya:** [8. API web dengan FastAPI](08-web-api.md), tempat semua ini digabungkan.
