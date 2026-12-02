# 1. Program pertamamu

!!! abstract "Di bab ini"

    - Membuat folder proyek dengan virtual environment-nya sendiri
    - Menginstal LunarPhaseORM
    - Terhubung ke database dan menjalankan query pertamamu
    - Memahami fungsi `async` dan `await`

---

## Buat folder proyek

Buat folder untuk blog dan sebuah **virtual environment** di dalamnya. Virtual environment adalah kumpulan package khusus untuk satu proyek, jadi package yang kamu instal untuk tutorial ini tidak tercampur dengan proyek lain.

=== "macOS / Linux"

    ```bash
    mkdir blog
    cd blog
    python3 -m venv .venv
    source .venv/bin/activate
    ```

=== "Windows (PowerShell)"

    ```powershell
    mkdir blog
    cd blog
    py -m venv .venv
    .venv\Scripts\Activate.ps1
    ```

    Kalau PowerShell bilang bahwa menjalankan script dinonaktifkan, izinkan sekali untuk user-mu dengan `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, lalu aktifkan lagi.

Sekarang prompt terminalmu diawali `(.venv)`. Artinya virtual environment sedang aktif. Kalau nanti kamu membuka terminal baru, masuk lagi ke folder ini dengan `cd`, lalu jalankan baris aktivasinya sekali lagi.

## Instal LunarPhaseORM

```bash
pip install lunarphase-orm
```

Perintah ini sekaligus memasang dukungan untuk **SQLite**, database yang tersimpan dalam satu file di disk. Tidak ada server yang perlu diinstal atau dijalankan, jadi sangat cocok untuk belajar. Kode yang sama nanti juga berjalan di PostgreSQL dan MySQL; yang berubah hanya alamat koneksinya.

## Tulis program pertamamu

Buat file bernama `hello.py` di folder `blog`:

```python title="hello.py"
--8<-- "docs_src/tutorial/blog/hello.py"
```

Jalankan:

```bash
python hello.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/hello.txt"
```

Programmu membuat file database `blog.db`, mengirim sebuah pertanyaan dalam SQL, lalu mencetak jawabannya.

## Apa yang barusan terjadi?

Mari kita bahas baris per baris.

`import asyncio`
:   Library bawaan Python untuk menjalankan kode `async`. Penjelasannya ada [di bawah](#kenapa-async-dan-await).

`async def main():`
:   Mendefinisikan function yang berisi program kita. `async` menandainya sebagai function yang boleh menunggu hal-hal yang lambat, seperti database.

`async with create_engine("sqlite:///blog.db") as engine:`
:   Membuka koneksi ke database, lalu menutupnya ketika blok yang menjorok ke dalam selesai.

    - Teks `"sqlite:///blog.db"` adalah **URL** database: jenis databasenya (`sqlite`) dan lokasinya (file `blog.db`, yang dibuat kalau belum ada).
    - **Engine** adalah object yang berbicara dengan database. `create_engine()` juga menjadikannya engine default, sehingga model yang kamu tulis di bab berikutnya bisa menemukannya sendiri.

`rows = await engine.fetch_all("SELECT 'Hello from the database!' AS greeting")`
:   Mengirim satu perintah SQL dan menunggu hasilnya.

    - `fetch_all()` mengembalikan list berisi baris-baris hasil, dan setiap baris berupa dictionary dari nama kolom ke nilainya. Karena itulah baris output pertama berbunyi `[{'greeting': 'Hello from the database!'}]`.
    - `rows[0]["greeting"]` mengambil baris pertama, lalu kolom `greeting`-nya.

    Kamu akan jarang menulis SQL seperti ini. Mulai bab berikutnya, LunarPhaseORM yang menuliskannya untukmu.

`asyncio.run(main())`
:   Menjalankan `main()` sampai selesai. Setiap program di tutorial ini diakhiri dengan baris ini.

## Kenapa async dan await?

Berbicara dengan database butuh waktu. Programmu mengirim pertanyaan, dan jawabannya datang sesaat kemudian: sering kurang dari satu milidetik di laptopmu, beberapa milidetik lewat jaringan.

Bayangkan seorang pelayan di restoran yang ramai. Setelah menyerahkan pesanan ke dapur, pelayan yang baik tidak berdiri di depan pintu dapur sampai masakannya jadi; ia mencatat pesanan dari meja lain sambil menunggu. `await` adalah momen itu: *"ini akan makan waktu; kerjakan hal lain dulu sampai jawabannya datang."*

Di script pendek tidak ada pekerjaan lain, jadi `await` hanya menunggu. Di aplikasi web yang melayani banyak pengunjung sekaligus, `await` membuat satu program bisa melayani semuanya sementara masing-masing menunggu database. Itulah sebabnya framework web Python modern, dan juga LunarPhaseORM, bersifat async.

Tiga aturan ini sudah cukup untuk tutorial ini:

1. Tulis `await` di depan setiap pemanggilan database: `await engine.fetch_all(...)`, dan nanti `await Author.create(...)`, `await post.save()`.
2. `await` hanya bisa dipakai di dalam function yang didefinisikan dengan `async def`.
3. Jalankan programmu dengan `asyncio.run(main())`. (Framework web melakukan ini untukmu.)

## Kesalahan umum

??? failure "`RuntimeWarning: coroutine '...' was never awaited`"

    Kamu memanggil method database tanpa `await`:

    ```python
    rows = engine.fetch_all("SELECT 1")   # await-nya lupa
    ```

    Tanpa `await`, Python tidak menjalankan pemanggilan itu. Kamu justru mendapat *coroutine*, semacam janji hasil yang tidak pernah diambil. Tergantung apa yang kamu lakukan setelahnya, kamu akan melihat `<coroutine object ...>` tercetak, error seperti `AttributeError: 'coroutine' object has no attribute 'name'`, dan peringatan ini di akhir. Tambahkan `await`.

??? failure "`SyntaxError: 'await' outside function`"

    `await` dipakai di luar function, langsung di level paling atas file (`'await' outside function`), atau di dalam function biasa yang memakai `def` (`'await' outside async function`). Pindahkan kodenya ke dalam `async def main():` dan jalankan dengan `asyncio.run(main())`.

??? failure "`RuntimeError: No database engine configured`"

    ```text
    RuntimeError: No database engine configured. Call lunarphase.create_engine(url) (or set_engine(engine)) before running queries.
    ```

    Sebuah query dijalankan sebelum `create_engine()` dipanggil. Buat engine-nya dulu, di awal `main()`.

## Terbiasa dengan framework lain?

??? tip "Terbiasa dengan Laravel?"

    - Laravel membaca pengaturan database dari `.env` dan `config/database.php`. Di LunarPhaseORM kamu memanggil `create_engine(url)` sekali ketika program dimulai; di aplikasi web, saat aplikasi start.
    - PHP menjalankan satu request per proses dan menunggu database secara diam-diam. Python menjalankan banyak request dalam satu proses, jadi setiap pemanggilan database ditulis dengan `await`.

??? tip "Terbiasa dengan Django atau SQLAlchemy?"

    - **Django** mengatur database di `settings.DATABASES`. Di sini, `create_engine(url)` memegang peran itu, dan model langsung memakai engine default tanpa pengaturan tambahan.
    - **SQLAlchemy** memakai `create_async_engine()` ditambah `AsyncSession` yang harus kamu oper ke mana-mana. LunarPhaseORM tidak punya session yang perlu dioper: `create_engine()` menetapkan engine default, dan object menyimpan dirinya sendiri dengan `await obj.save()`. Unit of Work tersedia kalau kamu ingin mengelompokkan beberapa perubahan.

---

**Ringkasan:** kamu membuat proyek, menginstal LunarPhaseORM, terhubung ke database SQLite, dan menjalankan query dengan `await`.

**Berikutnya:** [2. Model dan migrasi](02-models-and-migrations.md), tempat kamu menggambarkan tabel-tabel blog sebagai class Python.
