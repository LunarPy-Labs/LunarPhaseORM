# Tutorial

Tutorial ini mengajarkan LunarPhaseORM selangkah demi selangkah. Kamu akan membangun database sebuah **blog** kecil: para penulis yang menulis postingan. Setiap bab menambahkan satu konsep, menjelaskannya dengan bahasa sederhana, dan menampilkan output persis seperti yang seharusnya kamu lihat.

## Yang kamu butuhkan

- **Python 3.9 atau lebih baru.** Cek dengan `python --version` (di Windows: `py --version`).
- **Terminal** (Terminal di macOS, PowerShell di Windows) dan sebuah code editor.
- **Dasar Python:** variabel, function, class, list, dan dictionary.

Kamu **tidak** perlu menguasai SQL, `async`/`await`, atau ORM lain. Tutorial ini menjelaskan apa yang kamu perlukan, tepat saat kamu memerlukannya.

## Cara mengikutinya

1. Baca penjelasannya.
2. Ketik kodenya sendiri, atau salin dengan tombol di pojok kanan atas setiap blok kode.
3. Jalankan, lalu bandingkan hasilnya dengan blok **Output**.

Setiap program dan setiap output di tutorial ini dijalankan otomatis oleh test proyek, jadi kalau output-mu berbeda, berarti ada yang berbeda di kodemu. Setiap bab ditutup dengan kesalahan yang paling sering dibuat pemula, lengkap dengan pesan error dan cara memperbaikinya.

Kode programnya sengaja ditulis dalam bahasa Inggris (nama variabel, data contoh, dan teks yang dicetak), supaya output-mu sama persis dengan yang ditampilkan.

## Daftar bab

| Bab | Yang akan kamu pelajari |
|---|---|
| [1. Program pertamamu](01-first-program.md) | Menginstal LunarPhaseORM, terhubung ke database, dan arti `async` serta `await` |
| [2. Model dan migrasi](02-models-and-migrations.md) | Menggambarkan tabel sebagai class Python dan membuatnya dengan migrasi |
| [3. Membuat, membaca, mengubah, menghapus](03-crud.md) | Menyimpan, memuat, mengubah, dan menghapus baris, serta melihat SQL yang dijalankan |
| [4. Mencari data](04-finding-data.md) | Menyaring, menggabungkan kondisi, mengurutkan, menghitung, dan membagi hasil menjadi halaman |
| [5. Relasi antar tabel](05-relations.md) | Berpindah dari postingan ke penulisnya dan sebaliknya, dan kenapa loop tidak menyebabkan query "N+1" |
| [6. Mengubah model](06-changing-models.md) | Menambah kolom dan tabel, tag many-to-many, dan membatalkan migrasi |
| [7. Transaksi](07-transactions.md) | Membuat beberapa perubahan berhasil atau gagal bersama-sama, dan membiarkan Unit of Work menyimpan untukmu |
| [8. API web dengan FastAPI](08-web-api.md) | Membangun dan mencoba API kecil di atas semua yang sudah dipelajari |
| [9. Testing dan data contoh](09-testing.md) | Factory, seeder, dan test otomatis untuk API dengan pytest |
| [10. Menuju production](10-production.md) | PostgreSQL atau MySQL, konfigurasi, deploy, connection pool, dan checklist |

Setelah tutorial, [Cara kerjanya](../concepts/how-it-works.md) menjelaskan apa yang terjadi di dalam LunarPhaseORM, dan [Glosarium](../concepts/glossary.md) berisi semua istilahnya.

!!! tip "Sudah pernah memakai ORM?"

    Setiap bab ditutup dengan kotak **Terbiasa dengan Laravel?** dan **Terbiasa dengan Django atau SQLAlchemy?** yang memetakan apa yang sudah kamu tahu ke LunarPhaseORM. Baca sekilas penjelasannya, jalankan kodenya, lalu baca kotak-kotak itu.
