# Terhubung ke database

Panduan ini membahas semua hal di antara programmu dan server database: driver, URL, engine beserta opsinya, logging, connection pool, read replica, dan type hints.

!!! tip "Baru mengenal LunarPhaseORM?"

    Mulai dari [tutorial](tutorial/index.md). [Bab 1](tutorial/01-first-program.md) menginstal LunarPhaseORM dan menghubungkannya ke database langkah demi langkah.

---

## Instal driver {#install-a-driver}

| Database | Instal | Driver |
|---|---|---|
| SQLite | `pip install lunarphase-orm` | aiosqlite, selalu disertakan |
| PostgreSQL | `pip install "lunarphase-orm[postgres]"` | asyncpg |
| MySQL | `pip install "lunarphase-orm[mysql]"` | aiomysql, ditambah `cryptography` untuk autentikasi default MySQL 8 |

## URL database {#database-urls}

| Database | Bentuk URL |
|---|---|
| SQLite | `sqlite:///app.db` (relatif terhadap folder saat ini), `sqlite:////var/data/app.db` (absolut: empat garis miring), `sqlite:///:memory:` (di memori, hilang saat engine memutus koneksi) |
| PostgreSQL | `postgresql://user:password@host:5432/dbname`; `postgres://` dan `postgresql+asyncpg://` juga bisa |
| MySQL | `mysql://user:password@host:3306/dbname`; `mysql+aiomysql://` juga bisa |

- Port boleh tidak ditulis kalau nilainya default (5432, 3306).
- Karakter khusus di nama user atau password harus ditulis dengan percent-encoding: `urllib.parse.quote(password, safe="")` mengubah `p@ss` menjadi `p%40ss`.
- Scheme yang tidak didukung memunculkan `ValueError`.

## Buat engine {#create-the-engine}

```python
from lunarphase import create_engine

engine = create_engine("postgresql://app:secret@localhost/app")
```

- **`create_engine()` menjadikan engine-nya sebagai default.** Model memakai engine default, jadi query tidak butuh argumen engine. `set_engine(engine)` mengganti engine default belakangan, dan `get_engine()` mengembalikannya.
- **Koneksi dibuka otomatis.** Query pertama membuka koneksinya (atau pool-nya). `await engine.disconnect()` menutupnya; lakukan itu saat programmu selesai.
- **`async with`** membuka koneksi di awal blok dan menutupnya di akhir blok, cocok untuk script:

    ```python
    async with create_engine("sqlite:///app.db") as engine:
        ...
    ```

- **Framework web** membuka koneksi saat startup dan menutupnya saat shutdown untukmu ([Framework web](web-frameworks.md)).
- **Beberapa database:** query selalu memakai engine default. `save()` dan `delete()` menerima `engine=` untuk menulis lewat engine lain.

### Opsi {#options}

```python
engine = create_engine(
    url,
    echo=False,           # print every statement (see below)
    pool_size=None,       # PostgreSQL / MySQL: maximum connections (default 10)
    pool_min_size=None,   # connections kept open
    pool_recycle=None,    # seconds: renew connections
    connect_timeout=None, # seconds to wait for a new connection
    connect_args=None,    # anything else for the driver
    replicas=None,        # read replica URLs
    sticky=True,          # after a write, read from the primary
)
```

Setiap opsi dijelaskan di bawah: [echo](#seeing-the-sql), [pool](#connection-pools), [replica](#read-replicas).

## Menjalankan SQL sendiri {#run-sql-yourself}

Engine bisa menjalankan SQL secara langsung saat kamu butuh sesuatu yang tidak disediakan query builder:

```python
rows = await engine.fetch_all("SELECT id, name FROM users WHERE age > ?", (18,))   # list of dicts
row = await engine.fetch_one("SELECT COUNT(*) AS n FROM users")                     # dict or None
await engine.execute("UPDATE users SET active = ? WHERE last_login < ?", (False, cutoff))
await engine.execute_many("INSERT INTO tags (name) VALUES (?)", [("a",), ("b",)])
```

- Tulis placeholder `?` di semua database; placeholder itu menjadi `$1` di PostgreSQL dan `%s` di MySQL.
- Kirim nilai sebagai parameter, jangan pernah dengan memformatnya ke dalam string SQL.
- Untuk mendapatkan object model dari SQL-mu sendiri, pakai `await User.raw(sql, params)` ([Query](query-builder.md#subqueries-and-raw-sql)).
- `engine.transaction()` mengelompokkan beberapa perintah ([Transaksi](unit-of-work.md)).

## Melihat SQL-nya {#seeing-the-sql}

Berikan `echo=True` untuk mencetak setiap perintah yang dikirim LunarPhaseORM beserta parameternya, ditambah `BEGIN` / `COMMIT` / `ROLLBACK`:

```python
engine = create_engine("sqlite:///app.db", echo=True)   # or later: engine.echo = True
```

```text
[lunarphase.sql] SELECT * FROM users WHERE users.age > ?  (18,)
```

- Output-nya adalah SQL yang diterima driver, jadi placeholder-nya `$1` di PostgreSQL dan `%s` di MySQL. Daftar parameter yang lebih panjang dari 500 karakter dipendekkan.
- Perintah-perintah itu dikirim ke logger `logging` standar bernama `lunarphase.sql`. `echo=True` mencatatnya di level `INFO` dan mencetaknya ke stdout kalau aplikasimu belum mengatur logging. Tanpa `echo`, kamu tetap bisa melihatnya dengan mengaktifkan `DEBUG` untuk logger itu:

    ```python
    import logging
    logging.getLogger("lunarphase.sql").setLevel(logging.DEBUG)
    ```

- CLI juga menerima `--echo`: `lunarphase migrate --echo`.
- Parameter dicatat apa adanya, jadi hindari `echo=True` di production kalau parameternya berisi data pribadi atau rahasia.
- Pesan lain, seperti replica yang tidak bisa dihubungi, dikirim ke logger `lunarphase`.

## Connection pool {#connection-pools}

Engine PostgreSQL dan MySQL menyimpan sebuah pool berisi beberapa koneksi. Atur ukuran dan setelannya dengan `create_engine()`:

```python
engine = create_engine(
    "postgresql://app:secret@db/app",
    pool_size=20,          # at most 20 connections
    pool_min_size=2,       # keep at least 2 open
    pool_recycle=1800,     # replace connections after 30 minutes (see below)
    connect_timeout=5,     # seconds to wait for a new connection
    connect_args={"server_settings": {"application_name": "api"}},  # anything else for the driver
)
```

| Opsi | PostgreSQL (`asyncpg.create_pool`) | MySQL (`aiomysql.create_pool`) | Default |
|---|---|---|---|
| `pool_size` | `max_size` | `maxsize` | 10 |
| `pool_min_size` | `min_size` | `minsize` | PostgreSQL 10 (paling banyak `pool_size`), MySQL 1 |
| `pool_recycle` | `max_inactive_connection_lifetime`: menutup koneksi yang **menganggur** selama ini | `pool_recycle`: mengganti koneksi yang **lebih tua** dari ini; jaga nilainya di bawah `wait_timeout` milik server | PostgreSQL 300 detik, MySQL tidak pernah |
| `connect_timeout` | `timeout` | `connect_timeout` | 60 detik |
| `connect_args` | argumen keyword lainnya, misalnya `ssl`, `command_timeout`, `server_settings` | argumen keyword lainnya, misalnya `ssl`, `charset` | |

- Setiap proses punya pool-nya sendiri. Dengan beberapa worker (`uvicorn --workers 4`), totalnya adalah jumlah worker × `pool_size`; jaga angka itu tetap di bawah batas koneksi database ([Menuju production](tutorial/10-production.md#connection-pool)).
- SQLite memakai satu koneksi, jadi opsi-opsi pool diterima lalu diabaikan di sana (kode yang sama bisa berjalan di SQLite saat test). `connect_args` diteruskan ke `aiosqlite.connect()`, misalnya `{"timeout": 10}`.
- Nilai yang berasal dari URL (host, user, database) atau yang diatur sendiri oleh LunarPhaseORM (`autocommit` di MySQL, `isolation_level` di SQLite) tidak bisa diisi lewat `connect_args`.
- **PgBouncer dan pooler di cloud** dalam mode transaction bentrok dengan cache prepared statement milik asyncpg. Matikan cache itu dengan `connect_args={"statement_cache_size": 0}`, atau pakai PgBouncer 1.21+ dengan `max_prepared_statements` yang sudah diisi.

## Read replica {#read-replicas}

Kirim pembacaan ke replica dan semua yang lain ke primary:

```python
engine = create_engine(
    "postgresql://app:secret@primary/app",
    replicas=["postgresql://app:secret@replica1/app", "postgresql://app:secret@replica2/app"],
)
```

- **Apa dikirim ke mana:** perintah `SELECT` (dan `WITH ... SELECT`) di luar transaksi dikirim ke replica secara bergiliran. `INSERT`, `UPDATE`, `DELETE`, DDL, perintah di dalam `engine.transaction()`, dan pembacaan yang mengunci baris (`FOR UPDATE`, `FOR SHARE`) dikirim ke primary.
- **Membaca hasil tulisanmu sendiri:** replica sedikit tertinggal dari primary. Setelah sebuah task menulis, pembacaan berikutnya dari task itu dikirim ke primary (`sticky=True`, default-nya), jadi request yang membuat sebuah baris lalu membacanya kembali bisa melihat baris itu. Setiap request di server ASGI berjalan di task-nya sendiri, jadi ini berlaku per request. Berikan `sticky=False` untuk tetap mengirim pembacaan ke replica.
- **Memaksa ke primary:** `with engine.primary():` (atau `async with`) mengirim setiap perintah di dalam blok itu ke primary. Migrasi dan `make:migration` selalu memakai primary.
- **Replica yang tidak bisa dihubungi:** saat sebuah replica tidak bisa dihubungi, pembacaannya dicoba lagi di replica berikutnya, atau di primary kalau tidak ada replica yang tersisa. Replica itu tidak dipakai selama 30 detik, dan sebuah peringatan dicatat di logger `lunarphase`. Error lain (query yang salah, tabel yang tidak ada) dimunculkan seperti biasa.
- Replica memakai opsi pool yang sama dengan primary. Dengan `echo=True`, perintah-perintahnya dicatat sebagai `[replica 1] SELECT ...`.
- `engine.disconnect()` juga menutup koneksi ke replica.

## Type hints {#type-hints}

LunarPhaseORM menyertakan type hints (penanda `py.typed`), jadi editor dan type checker (mypy, pyright) memahami query-mu:

```python
users = await User.where(User.age > 18).all()      # List[User]
first = await User.query().first()                  # Optional[User]
rows = await User.query().values("name")            # List[Dict[str, Any]]
engine: DatabaseEngine = create_engine("sqlite:///app.db")
```

Nilai field yang dibaca dari sebuah instance (`user.age`) bertipe `Any`.
