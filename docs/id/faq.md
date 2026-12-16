# FAQ dan pemecahan masalah

Jawaban untuk pertanyaan yang sering muncul, lalu pesan error yang paling sering ditemui, beserta penyebab dan cara memperbaikinya. Pakai fitur pencarian di browser-mu (++ctrl+f++ atau ++cmd+f++) dengan beberapa kata dari error-mu.

---

## Pertanyaan {#questions}

??? question "Versi Python dan database apa saja yang didukung?"

    Python 3.9 atau lebih baru, dengan SQLite, PostgreSQL, dan MySQL 8. Test suite dijalankan di SQLite, PostgreSQL 17, dan MySQL 8.4. `INTERSECT` dan `EXCEPT` butuh MySQL 8.0.31 atau lebih baru, dan menghapus kolom di SQLite butuh SQLite 3.35 atau lebih baru. MariaDB belum diuji.

??? question "Apakah ada API sinkron?"

    Tidak ada. Setiap pemanggilan database ditulis dengan `await`. Di script, letakkan kodemu di `async def main()` dan jalankan `asyncio.run(main())` ([bab 1](tutorial/01-first-program.md)). Di Jupyter dan IPython, kamu bisa langsung memakai `await` di sebuah cell: `posts = await Post.all()`.

??? question "Apakah aku perlu menginstal Rust?"

    Tidak. Package di PyPI sudah menyertakan extension hasil kompilasi untuk platform yang umum, dan semuanya juga punya implementasi Python murni. Isi `LUNARPHASE_DISABLE_RUST=1` untuk memakai Python saja.

??? question "Bagaimana cara melihat SQL yang dijalankan LunarPhaseORM?"

    `create_engine(url, echo=True)`, atau `engine.echo = True` untuk sebagian program saja. Perintah-perintahnya dikirim ke logger `lunarphase.sql` ([Melihat SQL-nya](getting-started.md#seeing-the-sql)).

??? question "Bagaimana cara membuat tabel tanpa migrasi, di script atau notebook?"

    Cara yang didukung adalah migrasi. Untuk database sekali pakai, kamu bisa menjalankan SQL yang akan dibuat oleh `make:migration`:

    ```python
    from lunarphase.migrations.diff import MigrationDiff

    for sql in (await MigrationDiff.generate_diff([Author, Post]))[0]:
        await engine.execute(sql)
    ```

    Ini adalah API internal dan bisa berubah.

??? question "Bisakah aku memakai LunarPhaseORM dengan database yang sudah ada?"

    Bisa. Tulis model yang `__tablename__` dan nama field-nya cocok dengan tabel dan kolom yang sudah ada. Lalu jalankan `lunarphase make:migration check` dan **baca** hasilnya sebelum menjalankan migrasi:

    - kolom tabel yang tidak dideklarasikan di modelmu menjadi `DROP COLUMN`, yang menghapus datanya: tambahkan field itu ke model, atau hapus baris itu dari migrasinya;
    - tabel yang tidak punya model dibiarkan saja.

??? question "Bisakah aku menulis SQL sendiri?"

    Bisa: `await engine.fetch_all(sql, params)` mengembalikan dictionary, `await Post.raw(sql, params)` mengembalikan object model, dan `Raw(sql, *params)` menyisipkan SQL di dalam `where()`. Tulis placeholder `?` dan kirim nilainya sebagai parameter ([Menjalankan SQL sendiri](getting-started.md#run-sql-yourself)).

??? question "Bagaimana cara menyimpan nilai uang?"

    Belum ada `DecimalField`, dan float tidak bisa menyimpan jumlah uang dengan tepat. Simpan jumlah sen sebagai bilangan bulat (`price_cents = IntegerField()`), lalu konversi saat menampilkannya.

??? question "Bagaimana cara menangani zona waktu?"

    Simpan datetime UTC yang naive: `datetime.now(timezone.utc).replace(tzinfo=None)`, lalu konversi ke zona waktu pengguna saat menampilkannya. `DateTimeField` tidak mengonversi nilai yang punya zona waktu, jadi kalau dicampur dengan nilai naive, hasil perbandingannya salah di SQLite.

??? question "Kenapa relasi tidak menampilkan baris yang baru saja kutambahkan?"

    Relasi yang dimuat lewat sibling loading atau `with_relations()` disimpan di object. Panggil `obj.clear_relation_cache("posts")`, atau muat ulang object-nya ([Cache dan penyegaran](relations-and-batching.md#caching-and-refreshing)).

??? question "Kenapa perubahanku di dalam Unit of Work atau request tetap tersimpan setelah terjadi error?"

    `save()`, `create()`, `delete()`, dan `query.update()` langsung menulis, juga di dalam Unit of Work. Hanya perubahan pada object yang dilacak dan object yang didaftarkan yang menunggu commit. Pakai `uow.register_new(obj)` sebagai ganti `create()`, atau `engine.transaction()` di sekitar beberapa penulisan ([Penulisan yang tidak menunggu](unit-of-work.md#writes-that-do-not-wait)).

??? question "Bagaimana cara membagi tabel yang sangat besar per halaman secara efisien?"

    `paginate()` memakai `OFFSET`, yang makin lambat untuk halaman yang jauh dari awal. Untuk tabel besar, lanjutkan dari baris terakhir yang sudah kamu lihat:

    ```python
    page = await Post.where(Post.id > last_id).order_by("id").limit(100).all()
    last_id = page[-1].id if page else last_id
    ```

??? question "Apakah LunarPhaseORM siap untuk production?"

    Versi 1.0 adalah rilis stabil pertama. Versinya mengikuti semantic versioning: breaking change hanya datang bersama versi mayor baru, dan [changelog](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/CHANGELOG.md) mencantumkannya beserta langkah upgrade-nya. Test suite dijalankan di ketiga database pada setiap perubahan. Kunci versi mayornya di daftar requirements-mu (`lunarphase-orm>=1,<2`), dan baca changelog sebelum upgrade. [Bab 10](tutorial/10-production.md) berisi checklist sebelum aplikasi dipakai pengguna sungguhan.

??? question "Apakah LunarPhaseORM cepat?"

    Benchmark melawan SQLAlchemy dan Tortoise ORM dijalankan di setiap perubahan; hasil dan metodenya ada di [BENCHMARK.md](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/BENCHMARK.md).

---

## Pesan error {#error-messages}

### Async dan pengaturan awal {#async-and-setup}

??? failure "`RuntimeWarning: coroutine '...' was never awaited`, atau `'coroutine' object has no attribute ...`"

    Pemanggilan database atau relasi dipakai tanpa `await`. Tambahkan `await`: `posts = await author.posts`. ([Bab 1](tutorial/01-first-program.md#kesalahan-umum))

??? failure "`SyntaxError: 'await' outside function` / `outside async function`"

    `await` dipakai di luar function `async def`. Pindahkan kodenya ke dalam `async def main()` dan jalankan dengan `asyncio.run(main())`.

??? failure "`RuntimeError: No database engine configured`"

    Sebuah query dijalankan sebelum `create_engine()` dipanggil. Buat engine-nya di awal program, atau saat aplikasi start.

??? failure "`ImportError: asyncpg is required for PostgreSQL support` (atau `aiomysql is required for MySQL support`)"

    Driver-nya belum terinstal: `pip install "lunarphase-orm[postgres]"` atau `pip install "lunarphase-orm[mysql]"`.

### Model dan query {#models-and-queries}

??? failure "`TypeError: Post() got unexpected field(s): ...`"

    Ada keyword argument yang bukan field model tersebut. Cocokkan ejaannya dengan model.

??? failure "`TypeError: Expected a condition such as User.age > 18, got False`"

    `where()` hanya menerima `True` atau `False` biasa: kondisinya memakai `is` (`Post.published is True`) atau ditulis dengan object, bukan class (`post.published == True`). Tulis `Post.published == True`. ([Bab 4](tutorial/04-finding-data.md#kesalahan-umum))

??? failure "`TypeError: SQL conditions have no truth value. Combine them with & (and), | (or) and ~ (not)`"

    `and`, `or`, dan `not` milik Python dipakai pada kondisi. Pakai `&`, `|`, dan `~`, dengan tanda kurung di sekitar setiap perbandingan: `(Post.views > 10) | (Post.published == True)`, atau `or_(...)`.

??? failure "`ValueError: Post has no relation named '...'`"

    `with_relations()` menerima nama yang bukan atribut relasi di model itu. Periksa ejaannya, dan untuk relasi bertingkat, periksa setiap bagian dari nama yang dipisahkan titik.

??? failure "`NameError: name 'Post' is not defined` di sebuah model"

    Sebuah relasi atau foreign key menyebut class yang baru didefinisikan lebih bawah di file. Tulis `lambda: Post`, bukan `Post`. ([Bab 5](tutorial/05-relations.md#kesalahan-umum))

??? failure "`AttributeError: 'NoneType' object has no attribute ...`"

    `first()` tidak menemukan apa-apa dan mengembalikan `None`. Periksa `None` lebih dulu sebelum memakai hasilnya.

### Error database {#database-errors}

??? failure "`no such table: ...` (SQLite) / `relation "..." does not exist` (PostgreSQL) / `Table '...' doesn't exist` (MySQL)"

    Migrasinya belum dijalankan di database ini, atau program memakai URL database yang berbeda dengan perintah `lunarphase`. Jalankan `lunarphase migrate` dengan URL yang sama.

??? failure "`table posts has no column named ...` / `no such column`"

    Model sudah punya field yang belum ada di tabel. Jalankan `lunarphase make:migration ...` dan `lunarphase migrate`. ([Bab 6](tutorial/06-changing-models.md#kesalahan-umum))

??? failure "`UNIQUE constraint failed` / `duplicate key value violates unique constraint` / `Duplicate entry`"

    Baris dengan nilai itu sudah ada di kolom yang `unique`. Muat baris yang sudah ada, jangan dibuat lagi, atau pakai nilai lain.

??? failure "`FOREIGN KEY constraint failed` / `violates foreign key constraint` / `Cannot add or update a child row`"

    Sebuah foreign key menunjuk ke baris yang tidak ada, atau penghapusan ditolak karena masih ada baris lain yang menunjuk ke baris itu (`on_delete="RESTRICT"`). Buat baris induknya dulu, atau pilih `on_delete` yang lain.

??? failure "`NOT NULL constraint failed` / `null value in column ... violates not-null constraint` / `Column ... cannot be null`"

    Field yang wajib diisi (`nullable=False`) tidak punya nilai. Berikan nilainya, atau beri field itu `default`.

### Migrasi {#migrations}

??? failure "`error: ModuleNotFoundError: No module named 'models'` dari `lunarphase`"

    Perintahnya tidak bisa meng-import model-modelmu. Jalankan perintahnya di folder proyek, dan periksa `LUNARPHASE_MODELS` atau `--models`. ([Bab 2](tutorial/02-models-and-migrations.md#kesalahan-umum))

??? failure "`syntax error at or near "AUTOINCREMENT"` (PostgreSQL) atau error 1064 di dekat `AUTOINCREMENT` (MySQL)"

    Migrasinya dibuat di SQLite. Buat migrasi di jenis database tempat kamu deploy. ([Bab 10](tutorial/10-production.md#migrasi-hanya-untuk-satu-jenis-database))

??? failure "`OperationalError: near "DROP": syntax error` di SQLite"

    Migrasinya menghapus kolom, dan itu butuh SQLite 3.35 atau lebih baru. Cek versinya dengan `python -c "import sqlite3; print(sqlite3.sqlite_version)"` dan pakai Python yang lebih baru. Migrasi yang gagal tidak mengubah apa pun.

??? failure "Sebuah migrasi akan menghapus kolom yang kuganti namanya"

    Mengganti nama field terlihat seperti menghapus field lalu menambah field baru. Edit migrasinya supaya memakai `ALTER TABLE ... RENAME COLUMN ...` sebagai gantinya ([Membuat migrasi](migrations-cli.md#generating-a-migration)).

### Koneksi {#connections}

??? failure "`password authentication failed` / `Access denied for user`"

    Nama user atau password di URL salah. Tulis karakter khusus di password dengan percent-encoding.

??? failure "`ConnectionRefusedError: ... Connect call failed`"

    Tidak ada server database yang menjawab di host dan port itu. Pastikan server-nya berjalan dan port-nya benar.

??? failure "`sorry, too many clients already` / `Too many connections`"

    Koneksi yang dibuka lebih banyak daripada yang diizinkan database. Turunkan `pool_size` atau jumlah worker. ([Bab 10](tutorial/10-production.md#connection-pool))

??? failure "`MySQL server has gone away` / `Lost connection to MySQL server`"

    MySQL menutup koneksi yang menganggur. Isi `pool_recycle` dengan nilai di bawah `wait_timeout` milik server.

??? failure "`DuplicatePreparedStatementError` / `prepared statement "..." does not exist` dengan PgBouncer"

    PgBouncer atau pooler cloud dalam mode transaction bentrok dengan cache statement milik asyncpg. Pakai `create_engine(url, connect_args={"statement_cache_size": 0})` ([Connection pool](getting-started.md#connection-pools)).

### Transaksi {#transactions}

??? failure "`RuntimeError` saat transaksi dengan task yang berjalan bersamaan selesai"

    Sebuah blok bersarang gagal sementara task lain sudah menulis di dalamnya, jadi me-rollback blok itu saja akan ikut membatalkan pekerjaan task lain. Karena itu seluruh transaksi di-rollback. Hindari berbagi satu transaksi di antara task-task yang masing-masing membuka blok bersarang ([Task yang berjalan bersamaan](unit-of-work.md#concurrent-tasks)).

??? failure "Perubahanku tetap tersimpan padahal terjadi exception"

    Exception-nya ditangkap di dalam `async with engine.transaction():`, jadi blok itu selesai dengan normal dan melakukan commit. Tangkap exception di luar blok. ([Bab 7](tutorial/07-transactions.md#kesalahan-umum))
