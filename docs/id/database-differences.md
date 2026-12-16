# Perbedaan antar database

LunarPhaseORM meng-compile query yang sama untuk SQLite, PostgreSQL, dan MySQL. Halaman ini menjelaskan apa saja yang dibuat sama oleh ORM di ketiganya, opsi mana yang memberi satu hasil yang sama di mana pun kalau kamu memintanya, dan apa yang masih mengikuti aturan masing-masing database.

Semuanya diperiksa oleh test suite terhadap SQLite, MySQL 8.4, dan PostgreSQL 17 (`tests/test_query_fuzz.py`, `tests/test_dialect_consistency.py`).

---

## Sama di semua database {#same-on-every-database}

| Topik | Perilaku |
|---|---|
| `== None` / `!= None` | Di-compile menjadi `IS NULL` / `IS NOT NULL`. |
| `in_([])` yang kosong | Tidak cocok dengan apa pun (`not_in([])` cocok dengan semuanya), bukan menghasilkan syntax error. |
| Pembagian | `/` adalah pembagian sungguhan (`7 / 2` hasilnya `3.5`). Pembagian dengan nol menghasilkan `NULL`; PostgreSQL sendiri akan memunculkan error. |
| Tipe aggregate | `Count` → `int`, `Avg` → `float` dengan presisi penuh, `Sum` → `int` untuk kolom integer dan `float` untuk kolom float, `Min` / `Max` → tipe kolomnya. Tanpa ini, MySQL mengembalikan `Decimal` dan membulatkan `AVG` ke 4 desimal, dan PostgreSQL mengembalikan `Decimal`. |
| Tipe di `values()` | Kolom model dikonversi seperti pada object: `datetime` (kalau tidak, berupa teks di SQLite), `bool` (kalau tidak, berupa `0` / `1` di SQLite dan MySQL), dan JSON yang sudah di-decode. |
| Jumlah dari `update()` / `delete()` | Jumlah baris yang cocok. MySQL biasanya hanya menghitung baris yang nilainya benar-benar berubah. |
| JSON `null` | Berperilaku seperti SQL `NULL` dan seperti key yang tidak ada. |
| Perbandingan JSON | Angka dibandingkan sebagai angka dan string sebagai string (membedakan huruf besar-kecil). |
| `Sum` / `Min` / `Max` atas JSON path | `int` untuk bilangan bulat, selain itu `float`. Kalau tidak, `Min` / `Max` di MySQL mengembalikan teks JSON. |
| Operasi himpunan | `a.union(b).intersect(c)` dievaluasi dari kiri ke kanan; kalau tidak, PostgreSQL dan MySQL memberi `INTERSECT` prioritas lebih tinggi. |
| `offset()` tanpa `limit()` | Valid di mana pun; SQLite dan MySQL membutuhkan `LIMIT`, yang ditambahkan untukmu. |
| `?` di dalam teks SQL | Hanya placeholder yang dikonversi menjadi `$1` / `%s`; `?` di dalam string literal di `Raw()` dibiarkan apa adanya. |

---

## Hasil yang sama kalau kamu memintanya {#same-result-when-you-ask-for-it}

Secara default, setiap database tetap memakai perilaku aslinya, jadi query yang sudah ada tidak berubah arti. Pakai opsi-opsi ini kalau hasilnya tidak boleh bergantung pada database:

| Kebutuhan | Pakai |
|---|---|
| Mencocokkan pola tanpa membedakan huruf besar-kecil | `User.name.ilike("ad%")` atau `.like("ad%", case_sensitive=False)` |
| Mencocokkan pola dengan membedakan huruf besar-kecil | `User.name.like("Ad%", case_sensitive=True)` |
| `%` atau `_` literal di dalam pola | Escape dengan backslash di `ilike()` / `case_sensitive=`: `ilike("100\\%")` |
| Perbandingan "sama dengan" tanpa membedakan huruf besar-kecil | `User.email.lower() == "ada@example.com"` (bandingkan dengan nilai berhuruf kecil) |
| NULL di depan atau di belakang | `order_by("last_login", "desc", nulls="last")` |
| Pengurutan tanpa membedakan huruf besar-kecil | `order_by(User.name.lower())` |

`ilike()` dan `case_sensitive=` hanya mengubah aturan huruf besar-kecil: aksen tetap diperhitungkan di semua database, jadi `"café"` tidak cocok dengan `"cafe"`. Di MySQL, keduanya memakai collation `utf8mb4_bin`, yang membutuhkan koneksi `utf8mb4` (default-nya).

---

## Masih bergantung pada database {#still-database-specific}

### Huruf besar-kecil dan aksen di `==`, `like()` biasa, dan pengurutan {#case-and-accents-in-plain-like-and-sorting}

| Ekspresi | SQLite | PostgreSQL | MySQL (default `utf8mb4_0900_ai_ci`) |
|---|---|---|---|
| `name == "ada"` cocok dengan `"Ada"` | tidak | tidak | ya |
| `name.like("ada%")` cocok dengan `"Ada"` | ya | tidak | ya |
| `name.like("cafe")` cocok dengan `"café"` | tidak | tidak | ya (tidak membedakan aksen) |
| `data["name"].like("ada%")` cocok dengan `"Ada"` | ya | tidak | tidak (teks JSON bersifat biner) |
| `\` di `like()` biasa | karakter biasa | escape | escape |
| `ilike("école")` / `lower()` pada `"ÉCOLE"` | tidak cocok (hanya huruf ASCII yang diubah) | cocok | cocok |
| `order_by("name")` | urutan byte (`"B"` sebelum `"a"`) | collation database (`en_US`: alfabetis, awalnya mengabaikan tanda baca) | collation (tidak membedakan huruf besar-kecil) |

`lower()` / `upper()` dan `LIKE` yang tidak membedakan huruf besar-kecil di SQLite hanya berlaku untuk huruf ASCII, kecuali SQLite di-build dengan extension ICU.

### Urutan NULL tanpa `nulls=` {#null-order-without-nulls}

| | SQLite | PostgreSQL | MySQL |
|---|---|---|---|
| `order_by(col)` (urutan naik) | NULL di depan | NULL di belakang | NULL di depan |
| `order_by(col, "desc")` | NULL di belakang | NULL di depan | NULL di belakang |

### Perbedaan lainnya {#other-differences}

- **Foreign key** (`ForeignKeyField`) diberlakukan di ketiga database.
- **Mengubah kolom:** PostgreSQL memakai `ALTER COLUMN` dan MySQL memakai `MODIFY COLUMN`. SQLite tidak punya keduanya, jadi migrasi membangun ulang tabelnya, dengan foreign key dimatikan sementara (lihat [Migrasi, seeder, dan CLI](migrations-cli.md#sqlite-table-rebuilds)).
- **Key yang dibuat database di `bulk_create()`**: diisi di PostgreSQL dan SQLite 3.35+, tapi tidak di MySQL (object-objectnya tetap bernilai `None`).
- **`INTERSECT` / `EXCEPT`** membutuhkan MySQL 8.0.31 atau yang lebih baru.
- **Tipe kolom** yang dipakai migrasi: `FloatField` menjadi `REAL` (8 byte di SQLite dan MySQL) dan `DOUBLE PRECISION` di PostgreSQL; `DateTimeField` menjadi teks ISO-8601 di SQLite, `TIMESTAMP` di PostgreSQL, dan `DATETIME` di MySQL; `JSONField` menjadi `JSONB` di PostgreSQL.
- **SQL di `Raw()`** dikirim apa adanya, jadi mengikuti sintaks dan aturan database-nya.
- **Migrasi** berisi SQL untuk database tempat migrasi itu dibuat (`AUTOINCREMENT` di SQLite, `SERIAL` di PostgreSQL, `AUTO_INCREMENT` di MySQL), jadi buat migrasi di jenis database yang sama dengan tempat kamu men-deploy ([Menuju production](tutorial/10-production.md#migrasi-hanya-untuk-satu-jenis-database)).
- **Zona waktu:** `DateTimeField` menyimpan nilai apa adanya. Datetime yang punya zona waktu tidak dikonversi ke UTC, jadi di SQLite nilai itu dibandingkan dan diurutkan sebagai teks, dan mencampurnya dengan nilai naive (tanpa zona waktu) memberi hasil yang salah. Simpan datetime UTC yang naive.
