# 10. Menuju production

!!! abstract "Di bab ini"

    - Kapan pindah dari SQLite ke PostgreSQL atau MySQL
    - Menjauhkan alamat dan password database dari kodemu
    - Kenapa migrasi hanya berlaku untuk satu jenis database
    - Menjalankan migrasi saat deploy, dan menjalankan server tanpa `--reload`
    - Menentukan ukuran connection pool, dan apa yang perlu dimatikan
    - Checklist sebelum aplikasi dipakai pengguna sungguhan

---

**Production** adalah salinan aplikasimu yang dipakai pengguna sungguhan. Kesalahan kode atau data di sana lebih mahal daripada di laptopmu, jadi bab ini membahas cara melakukan hal yang sama dengan lebih hati-hati. Kamu tidak perlu server untuk membacanya; perintah-perintahnya adalah yang akan kamu jalankan di server.

## SQLite, PostgreSQL, atau MySQL?

| | SQLite | PostgreSQL / MySQL |
|---|---|---|
| Tempat data disimpan | file di samping aplikasimu | server database terpisah |
| Persiapan | tidak ada yang perlu diinstal | instal atau sewa server |
| Banyak pengunjung menulis bersamaan | satu penulisan pada satu waktu | banyak penulisan sekaligus |
| Beberapa server aplikasi berbagi data | tidak, file-nya ada di satu mesin | bisa |
| Cocok untuk | belajar, test, aplikasi kecil di satu server | sebagian besar aplikasi web |

LunarPhaseORM memberi hasil yang sama di ketiganya. Blog di tutorial ini sudah dijalankan di PostgreSQL 17 dan MySQL 8.4 dengan kode yang sama, dan mencetak output yang persis sama seperti di SQLite.

Instal driver untuk database-mu:

```bash
pip install "lunarphase-orm[postgres]"   # PostgreSQL, dengan asyncpg
pip install "lunarphase-orm[mysql]"      # MySQL, dengan aiomysql
```

## URL database

| Database | URL |
|---|---|
| SQLite | `sqlite:///blog.db` (file di folder saat ini), `sqlite:////var/data/blog.db` (path absolut: empat garis miring) |
| PostgreSQL | `postgresql://user:password@host:5432/blog` |
| MySQL | `mysql://user:password@host:3306/blog` |

- `5432` dan `3306` adalah port default; boleh tidak ditulis.
- Kalau password berisi karakter seperti `@`, `:`, atau `/`, tulis dalam bentuk percent-encoding: `@` menjadi `%40`. Di Python, `urllib.parse.quote(password, safe="")` melakukannya untukmu.

## Jauhkan URL dari kode

URL berisi password, sedangkan kode akan berakhir di repository git, log, dan screenshot. Sejak bab 8, `main.py` membaca URL dari environment variable:

```python
engine = create_engine(os.environ.get("LUNARPHASE_DATABASE_URL", "sqlite:///blog.db"))
```

Di server, isi `LUNARPHASE_DATABASE_URL` dengan URL production. Perintah `lunarphase` membaca variabel yang sama, jadi aplikasi dan migrasinya selalu memakai database yang sama. Cara mengisinya tergantung bagaimana kamu menjalankan aplikasinya: halaman pengaturan penyedia hosting-mu, `environment:` di Docker Compose, `Environment=` di service systemd, dan sebagainya.

## Migrasi hanya untuk satu jenis database

Migrasi yang dibuat berisi SQL untuk database tempat migrasi itu dibuat. Setiap database menulis beberapa hal secara berbeda, dimulai dari `id` otomatis:

| Database | Kolom `id` di migrasi yang dibuat |
|---|---|
| SQLite | `id INTEGER PRIMARY KEY AUTOINCREMENT` |
| PostgreSQL | `id SERIAL PRIMARY KEY` |
| MySQL | `id INT AUTO_INCREMENT PRIMARY KEY` |

Jadi migrasi yang kamu buat di SQLite tidak bisa dijalankan di PostgreSQL atau MySQL (lihat [Kesalahan umum](#kesalahan-umum)). Aturannya: **pakai jenis database yang sama di development dan di production**, dan buat migrasi di sana.

Di laptopmu, Docker bisa menjalankan server PostgreSQL dengan satu perintah:

```bash
docker run --name blog-db -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=blog -p 5432:5432 -d postgres:17
```

Untuk blog di tutorial ini, yang belum punya data sungguhan, pindah database berarti membuat ulang migrasinya:

=== "macOS / Linux"

    ```bash
    export LUNARPHASE_DATABASE_URL=postgresql://postgres:secret@localhost/blog
    rm -r migrations
    lunarphase make:migration create_blog_tables
    lunarphase migrate
    lunarphase db:seed
    ```

=== "Windows (PowerShell)"

    ```powershell
    $env:LUNARPHASE_DATABASE_URL = "postgresql://postgres:secret@localhost/blog"
    Remove-Item -Recurse migrations
    lunarphase make:migration create_blog_tables
    lunarphase migrate
    lunarphase db:seed
    ```

!!! warning "Hanya selama belum ada yang di production"

    Menghapus migrasi tidak apa-apa sebelum deploy pertama. Setelah itu, migrasi yang sudah dijalankan di database production adalah sejarah: jangan pernah dihapus atau diedit, tambahkan migrasi baru.

## Deploy: migrate, lalu jalankan

Setiap deploy mengikuti urutan yang sama:

1. Pasang versi baru kodemu beserta package-nya.
2. Jalankan migrasi yang baru: `lunarphase migrate`, dengan `LUNARPHASE_DATABASE_URL` berisi database production.
3. Jalankan aplikasinya, atau restart.

`lunarphase migrate` hanya menjalankan migrasi yang belum pernah dijalankan, jadi aman dijalankan di setiap deploy. Perintah ini keluar dengan status `1` kalau sebuah migrasi gagal, sehingga script deploy bisa berhenti sebelum menjalankan kode baru. Setiap migrasi berjalan dalam transaksi; di MySQL, perintah seperti `CREATE TABLE` tidak bisa di-rollback, jadi uji migrasinya dulu di salinan data.

!!! danger "Perintah yang menghapus data"

    `fresh`, `reset`, `refresh`, dan `rollback` menghapus tabel atau kolom beserta datanya. Perintah-perintah ini untuk development. Di production, perbaiki kesalahan dengan migrasi baru, dan selalu punya backup.

## Menjalankan server

Selama development kamu menjalankan `uvicorn main:app --reload`. Di server:

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 4
```

- Tanpa `--reload`: opsi itu mengawasi file, memakan resource, dan dimaksudkan untuk development.
- `--host 0.0.0.0` menerima koneksi dari mesin lain, bukan hanya dari server itu sendiri. Biasanya ada web server atau load balancer, seperti Nginx, di depannya yang menangani HTTPS.
- `--workers 4` menjalankan empat salinan aplikasi, sehingga bisa memakai empat core CPU.

## Connection pool

Membuka koneksi ke PostgreSQL atau MySQL butuh waktu. Karena itu LunarPhaseORM menyimpan sebuah **pool**: beberapa koneksi tetap terbuka dan dipinjamkan bergiliran ke setiap query, seperti tim operator telepon kecil yang siap sedia, bukan memasang saluran telepon baru untuk setiap panggilan.

```python
engine = create_engine(
    os.environ["LUNARPHASE_DATABASE_URL"],
    pool_size=10,         # paling banyak 10 koneksi per worker
    pool_recycle=1800,    # perbarui koneksi setelah 30 menit (lihat di bawah)
    connect_timeout=5,    # menyerah membuka koneksi baru setelah 5 detik
)
```

Nilai default-nya sudah cukup untuk memulai. Dua hal yang perlu diketahui:

- **Setiap worker punya pool-nya sendiri.** Dengan `--workers 4` dan `pool_size=10`, aplikasi bisa membuka sampai 40 koneksi. Database punya batas, default-nya 100 di PostgreSQL dan 151 di MySQL, yang dibagi dengan semua program lain yang memakainya. Jaga `workers × pool_size` tetap jauh di bawah batas itu.
- **MySQL menutup koneksi yang menganggur** setelah `wait_timeout` (default 8 jam, sering lebih singkat di penyedia hosting). Isi `pool_recycle` di bawah angka itu, supaya pool mengganti koneksi sebelum MySQL memutusnya.

SQLite tidak punya server dan memakai satu koneksi, jadi opsi-opsi ini diterima lalu diabaikan di sana; kode yang sama tetap berjalan di test. Semua opsinya ada di [Connection Pools](../getting-started.md#connection-pools).

## Matikan `echo`

`echo=True` mencetak setiap perintah **beserta nilainya**: alamat email, nama, kadang password atau token. Biarkan mati di production. LunarPhaseORM tetap mencatat masalah lewat module `logging` Python, di logger `lunarphase`; atur logging di aplikasimu supaya peringatan masuk ke log-mu.

## Saat aplikasi tumbuh: read replica

Aplikasi besar sering menambahkan **replica**: salinan database yang mengikuti database utama dan menjawab pembacaan. LunarPhaseORM mengirim pembacaan ke replica dan sisanya ke database utama:

```python
engine = create_engine(
    os.environ["LUNARPHASE_DATABASE_URL"],
    replicas=[os.environ["REPLICA_URL"]],
)
```

Kamu tidak membutuhkan ini untuk memulai. Lihat [Read Replicas](../getting-started.md#read-replicas) saat waktunya tiba.

## Checklist

- [ ] URL database diambil dari environment variable, bukan dari kode.
- [ ] Development memakai jenis database yang sama dengan production, dan migrasi dibuat di sana.
- [ ] Setiap migrasi dibaca sebelum di-commit.
- [ ] Deploy menjalankan `lunarphase migrate` sebelum menjalankan kode baru.
- [ ] Backup berjalan otomatis, dan kamu sudah pernah mencoba memulihkan salah satunya.
- [ ] `echo` mati.
- [ ] `workers × pool_size` jauh di bawah batas koneksi database.
- [ ] Tidak ada yang menjalankan `fresh`, `reset`, `refresh`, atau `rollback` di production.

## Kesalahan umum

??? failure "`PostgresSyntaxError: syntax error at or near "AUTOINCREMENT"` (atau error MySQL 1064 di dekat `AUTOINCREMENT`)"

    Migrasinya dibuat di SQLite, lalu dijalankan di PostgreSQL atau MySQL. Buat migrasi di database tempat kamu deploy (lihat [di atas](#migrasi-hanya-untuk-satu-jenis-database)).

??? failure "`InvalidPasswordError: password authentication failed for user "postgres"`"

    Nama user atau password di URL salah. Kalau password berisi karakter khusus, tulis dengan percent-encoding.

??? failure "`ConnectionRefusedError: ... Connect call failed`"

    Tidak ada yang menjawab di host dan port itu: server database tidak berjalan, port-nya salah, atau diblokir firewall. Kalau memakai Docker, pastikan container-nya berjalan (`docker ps`) dan `-p` sudah membuka port-nya.

??? failure "`sorry, too many clients already` (PostgreSQL) atau `Too many connections` (MySQL)"

    Aplikasi, bersama semua program lain, membuka lebih banyak koneksi daripada yang diizinkan database. Turunkan `pool_size` atau jumlah worker, atau naikkan batas di database.

??? failure "`MySQL server has gone away` atau `Lost connection to MySQL server` setelah lama tidak ada aktivitas"

    MySQL menutup koneksi yang menganggur lebih lama dari `wait_timeout`-nya. Isi `pool_recycle` dengan jumlah detik yang lebih kecil.

## Terbiasa dengan framework lain?

??? tip "Terbiasa dengan Laravel?"

    - Pengaturan `DB_*` di `.env` menjadi satu URL di `LUNARPHASE_DATABASE_URL`.
    - `php artisan migrate --force` di script deploy menjadi `lunarphase migrate`. Perintah ini tidak pernah meminta konfirmasi; `fresh` tanpa `--force` yang memintanya.
    - Setiap worker PHP-FPM memakai koneksi database-nya sendiri; di sini setiap worker Uvicorn punya pool-nya sendiri.

??? tip "Terbiasa dengan Django atau SQLAlchemy?"

    - **Django:** URL menggantikan `DATABASES` (seperti `dj-database-url`), `lunarphase migrate` menggantikan `manage.py migrate` saat deploy, dan `--workers` berperan seperti di Gunicorn.
    - **SQLAlchemy:** `pool_size` dan `pool_recycle` artinya sama seperti di `create_engine()`. Tidak ada `max_overflow`: `pool_size` adalah batas maksimumnya.

---

**Ringkasan:** kamu mempelajari kapan memilih PostgreSQL atau MySQL, cara menyimpan URL di environment variable, kenapa migrasi dibuat di database tempat kamu deploy, urutan deploy, cara menjalankan Uvicorn di server, seberapa besar connection pool, apa yang perlu dimatikan, dan apa yang perlu diperiksa sebelum aplikasi dipakai.

**Tutorial ini selesai.** Kamu sudah membangun blog dengan model, migrasi, relasi, transaksi, API web yang diuji, dan rencana production. Selanjutnya:

- [Cara kerjanya](../concepts/how-it-works.md) menjelaskan apa yang terjadi di dalam LunarPhaseORM.
- [Glosarium](../concepts/glossary.md) berisi istilah-istilah yang dipakai di dokumentasi ini.
- Panduan dan referensi (dalam bahasa Inggris) membahas setiap fitur secara detail: [Query Builder](../query-builder.md), [Relations](../relations-and-batching.md), [Unit of Work](../unit-of-work.md), [Migrations & CLI](../migrations-cli.md), [Web Frameworks](../web-frameworks.md), dan [Database Differences](../database-differences.md).
