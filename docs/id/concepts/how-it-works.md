# Cara kerja LunarPhaseORM

Tutorial menunjukkan apa yang perlu ditulis. Halaman ini menjelaskan apa yang terjadi di baliknya, dengan bahasa sederhana, supaya kamu bisa menebak apa yang akan dilakukan LunarPhaseORM dan memahami error-nya. Untuk detail di level kode, lihat [Core Architecture](../architecture.md) (dalam bahasa Inggris).

---

## 1. Dari sebaris Python ke SQL, lalu kembali

```mermaid
flowchart LR
    A["Post.where(Post.published == True)"] --> B["Object query"]
    B -->|"await .all()"| C["Compiler:<br>SQL untuk database ini"]
    C --> D["Engine:<br>memilih koneksi"]
    D --> E["Driver:<br>aiosqlite, asyncpg, atau aiomysql"]
    E --> F[("Database")]
    F -->|baris| G["Hydrator:<br>baris menjadi object Post"]
```

1. **Kondisi adalah object.** `Post.published` adalah sebuah *field*, bukan nilai, dan field mendefinisikan ulang `==`, `<`, `in_()`, dan yang lainnya. Karena itu `Post.published == True` tidak membandingkan apa pun; ia membangun gambaran kecil tentang kondisinya: "kolom `published`, operator `=`, nilai `True`".
2. **Object query mengumpulkan bagian-bagiannya.** `where()`, `order_by()`, `limit()`, dan lainnya masing-masing mengembalikan query baru dengan satu bagian tambahan. Belum ada yang menyentuh database.
3. **`await` meng-compile query** menjadi SQL untuk database milik engine. Query yang sama menjadi `WHERE posts.published = ?` di SQLite, `= $1` di PostgreSQL, dan `= %s` di MySQL. Nilai tidak pernah ditempelkan ke dalam teks SQL; nilai dikirim terpisah, dan itulah yang membuat SQL injection mustahil terjadi.
4. **Engine memilih koneksi:** koneksi milik transaksi yang sedang berjalan, satu koneksi dari pool, atau read replica (lihat [bagian 5](#5-engine-dan-koneksi)).
5. **Driver** mengirim SQL-nya dan mengembalikan baris-baris hasil.
6. **Hydrator** mengubah baris menjadi object. Sambil jalan, ia mengonversi nilainya: teks JSON menjadi `dict` atau `list`, `0`/`1` menjadi `bool`, dan di SQLite, teks menjadi `datetime`.

## 2. Siklus hidup sebuah object

```mermaid
stateDiagram-v2
    [*] --> Baru: Author(...)
    Baru --> Bersih: save() menjalankan INSERT
    [*] --> Bersih: dimuat oleh query
    Bersih --> Kotor: sebuah atribut berubah
    Kotor --> Bersih: save() menjalankan UPDATE
    Kotor --> Bersih: discard_changes()
    Bersih --> Terhapus: delete() menjalankan DELETE
```

- **Baru:** dibuat di Python, belum ada di database. `id`-nya `None`, jadi `save()` tahu bahwa ia harus melakukan `INSERT`.
- **Bersih:** object sama dengan barisnya di database. Saat dimuat atau disimpan, LunarPhaseORM menyimpan **snapshot**: salinan nilai-nilainya pada saat itu.
- **Kotor (dirty):** ada atribut yang berbeda dari snapshot. `save()` membandingkan setiap nilai dengan snapshot dan mengirim `UPDATE` yang hanya berisi kolom yang berubah. Kalau tidak ada yang berubah, tidak ada yang dikirim sama sekali.
- List dan dictionary di `JSONField` disalin ke snapshot, jadi perubahan langsung di dalamnya, seperti `post.data["key"] = 1`, juga terdeteksi.

## 3. Memuat baris terkait

Sebuah relasi bisa dimuat dengan empat cara:

| Cara | Kapan query-nya berjalan | Disimpan di object |
|---|---|---|
| **Lazy:** `await post.author` pada object tunggal | di baris itu | tidak |
| **Sibling loading:** sama, pada object dari query yang menghasilkan beberapa baris | saat pertama diakses, untuk **semua** object di hasil itu | ya |
| **Eager:** `Post.with_relations("author")` | tepat setelah query utama | ya |
| **Bersamaan:** `asyncio.gather(*(a.posts for a in authors))` | sekali, untuk semua akses yang sedang menunggu saat itu | tidak |

Sibling loading-lah yang membuat loop biasa tidak menjalankan satu query per baris:

```text
authors = await Author.all()       SELECT * FROM authors                          → Ada, Grace, Linus
await authors[0].posts             SELECT * FROM posts WHERE author_id IN (1,2,3)  → dibagi ke ketiganya
await authors[1].posts             (memori)
await authors[2].posts             (memori)
```

Object-object dari satu hasil saling mengingat secara lemah (*weak reference*): menyimpan satu object tidak membuat seluruh hasilnya tetap tersimpan di memori.

## 4. Transaksi dan Unit of Work

**Transaksi** (`async with engine.transaction():`) menyediakan satu koneksi khusus untuk blok itu, jadi setiap perintah di dalamnya berjalan di koneksi yang sama di antara `BEGIN` dan `COMMIT`. Exception yang keluar dari blok mengirim `ROLLBACK`. Transaksi di dalam transaksi lain menjadi `SAVEPOINT`, yang bisa di-rollback sendiri.

**Unit of Work** (`async with UnitOfWork().begin():`) menambahkan tiga hal di atasnya:

```mermaid
sequenceDiagram
    participant C as Kodemu
    participant U as Unit of Work
    participant D as Database
    C->>U: begin()
    C->>D: query
    D-->>C: object, dilacak, satu per baris
    C->>C: ubah atribut, daftarkan object baru atau yang dihapus
    C->>U: blok selesai
    U->>D: BEGIN
    U->>D: INSERT, UPDATE yang di-batch, DELETE
    U->>D: COMMIT
    Note over U,D: kalau error: ROLLBACK, dan object kembali ke nilai lamanya
```

1. **Identity map:** di dalam blok, sebuah baris selalu menjadi object Python yang sama, bagaimanapun cara memuatnya.
2. **Pelacakan:** object yang dimuat diawasi, dan yang berubah disimpan di akhir, tanpa `save()`.
3. **Satu commit:** semuanya ditulis dalam satu transaksi. Perubahan kolom yang sama di beberapa baris dikirim sebagai satu perintah yang di-batch.

## 5. Engine dan koneksi

- **SQLite:** satu koneksi yang dipakai bersama semua task. Perintah-perintah dijalankan satu per satu, dan selama sebuah task membuka transaksi, task lain menunggu sampai transaksinya selesai. Driver-nya, aiosqlite, menjalankan SQLite di thread latar belakang supaya programmu tidak terhenti selama SQLite bekerja.
- **PostgreSQL dan MySQL:** sebuah pool berisi beberapa koneksi, dipakai bersama semua task dalam satu proses ([detail](../getting-started.md#connection-pools)).
- **Read replica:** pembacaan di luar transaksi dikirim ke replica, sisanya ke database utama. Setelah sebuah task menulis, pembacaannya juga dikirim ke database utama, supaya ia melihat perubahannya sendiri.
- **Engine default:** `create_engine()` menjadikan engine baru sebagai engine default, dan dari situlah model menemukan database tanpa perlu diberi tahu.

## 6. Migrasi

```mermaid
flowchart LR
    M["Model-modelmu"] --> C{"make:migration<br>membandingkan"}
    S["Tabel yang ada<br>di database saat ini"] --> C
    C --> F["File migrasi:<br>upgrade() dan downgrade()<br>dalam SQL database itu"]
    F -->|"migrate"| D[("Database")]
    D --> T["_lunarphase_migrations:<br>nama dan batch setiap<br>migrasi yang sudah berjalan"]
```

- `make:migration` membaca model-modelmu serta tabel, kolom, index, dan foreign key yang benar-benar ada di database, lalu menulis SQL yang mengubah yang satu menjadi yang lain. SQL itu hanya berlaku untuk database yang dibacanya ([kenapa ini penting](../tutorial/10-production.md#migrasi-hanya-untuk-satu-jenis-database)).
- `migrate` menjalankan file yang belum tercatat, mulai dari yang paling lama. Setiap file berjalan dalam transaksi bersama catatannya, jadi migrasi yang gagal tidak meninggalkan perubahan setengah jadi (kecuali di MySQL, yang tidak bisa me-rollback `CREATE` atau `ALTER`).

## 7. Di mana peran Rust

LunarPhaseORM menyertakan extension hasil kompilasi yang opsional, ditulis dengan Rust, untuk membandingkan model dengan database saat `make:migration`. Semuanya juga punya versi Python murni, dan test suite menjalankan keduanya. Mengisi `LUNARPHASE_DISABLE_RUST=1` membuat LunarPhaseORM hanya memakai Python. Kecepatan query sehari-hari berasal dari desain di sisi Python: hydrator yang di-generate, sibling loading, dan penulisan yang di-batch ([hasil pengukuran](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/BENCHMARK.md)).
