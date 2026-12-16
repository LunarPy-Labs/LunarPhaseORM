# Glosarium

Istilah-istilah yang dipakai di dokumentasi ini, dengan bahasa sederhana, beserta tempat istilah itu pertama kali dijelaskan. Istilah dalam bahasa Inggris yang umum dipakai developer ditulis apa adanya.

---

**async / await**
:   Cara Python menulis kode yang menunggu hal-hal lambat, seperti database, tanpa menghentikan seluruh program. Setiap pemanggilan database di LunarPhaseORM ditulis dengan `await`, di dalam function `async def`. ([Bab 1](../tutorial/01-first-program.md#kenapa-async-dan-await))

**Baris** (row)
:   Satu data di dalam tabel, misalnya satu penulis.

**Batch** (migrasi)
:   Semua migrasi yang diterapkan oleh satu kali `lunarphase migrate`. `lunarphase rollback` membatalkan batch terakhir. ([Bab 2](../tutorial/02-models-and-migrations.md#jalankan-migrasinya))

**`CASCADE`**
:   Opsi foreign key: ketika baris yang ditunjuk dihapus, baris-baris yang menunjuk ke sana ikut terhapus. ([Bab 2](../tutorial/02-models-and-migrations.md#tulis-modelnya))

**Commit / rollback**
:   Akhir sebuah transaksi: **commit** menyimpan semua perubahannya, **rollback** membatalkan semuanya. ([Bab 7](../tutorial/07-transactions.md))

**Connection pool**
:   Beberapa koneksi database yang tetap terbuka dan dipakai ulang, supaya query tidak perlu menunggu koneksi baru setiap kali. ([Bab 10](../tutorial/10-production.md#connection-pool))

**Coroutine**
:   Apa yang dikembalikan function `async` ketika dipanggil tanpa `await`: hasil yang belum dihitung. Melihat `<coroutine object ...>` biasanya berarti ada `await` yang lupa ditulis.

**CRUD**
:   Create, read, update, delete (membuat, membaca, mengubah, menghapus): empat operasi dasar pada data. ([Bab 3](../tutorial/03-crud.md))

**Dialect**
:   Varian SQL yang dipakai sebuah database. SQLite, PostgreSQL, dan MySQL berbeda dalam detail, jadi LunarPhaseORM menulis SQL untuk masing-masing. ([Perbedaan antar database](../database-differences.md))

**Dirty** (kotor)
:   Object yang atributnya berubah sejak dimuat atau disimpan. `save()` hanya menulis kolom yang berubah. ([Bab 3](../tutorial/03-crud.md#mengubah))

**Eager loading**
:   Memuat sebuah relasi di awal, dengan `with_relations()`, bukan saat pertama kali dipakai. ([Bab 5](../tutorial/05-relations.md#memuat-lebih-awal-with_relations))

**Engine**
:   Object yang menghubungkan LunarPhaseORM dengan satu database, dibuat dengan `create_engine(url)`. ([Bab 1](../tutorial/01-first-program.md#apa-yang-barusan-terjadi))

**Factory**
:   Class yang membuat object dari sebuah model dengan nilai yang sudah disiapkan, untuk test dan data demo. ([Bab 9](../tutorial/09-testing.md#factory))

**Field**
:   Atribut model yang disimpan di sebuah kolom, misalnya `name = StringField()`.

**Fixture** (pytest)
:   Sesuatu yang diminta test lewat namanya, misalnya client yang terhubung ke database test. ([Bab 9](../tutorial/09-testing.md#testsconftestpy-database-untuk-test))

**Foreign key**
:   Kolom yang berisi primary key dari sebuah baris di tabel lain, misalnya `author_id`. Database menolak nilai yang tidak menunjuk ke mana pun. ([Bab 2](../tutorial/02-models-and-migrations.md#tulis-modelnya))

**Hydration**
:   Mengubah baris-baris yang dikembalikan database menjadi object model.

**Identity map**
:   Di dalam Unit of Work, jaminan bahwa satu baris selalu menjadi object Python yang sama. ([Bab 7](../tutorial/07-transactions.md#satu-object-per-baris))

**Index**
:   Struktur yang membuat database bisa menemukan baris berdasarkan sebuah kolom dengan cepat. Index **unique** juga melarang nilai yang sama muncul dua kali.

**Kolom** (column)
:   Satu jenis nilai di dalam tabel, seperti `name` atau `email`. Field-field sebuah model menggambarkan kolom-kolomnya.

**Lazy loading**
:   Memuat sebuah relasi hanya ketika dipakai, dengan `await post.author`.

**Many-to-many**
:   Relasi di mana masing-masing sisi bisa punya banyak dari sisi lainnya, seperti postingan dan tag. ([Bab 6](../tutorial/06-changing-models.md))

**Masalah N+1**
:   Satu query untuk sebuah daftar, lalu satu query lagi untuk setiap item di dalamnya. LunarPhaseORM menghindarinya dengan sibling loading. ([Bab 5](../tutorial/05-relations.md#masalah-n1-dan-kenapa-kamu-tidak-mengalaminya))

**Migrasi** (migration)
:   File berisi SQL yang mengubah struktur database, beserta SQL untuk membatalkannya. ([Bab 2](../tutorial/02-models-and-migrations.md#apa-itu-migrasi))

**Model**
:   Class Python yang menggambarkan sebuah tabel; object-objectnya adalah baris-baris tabel itu. ([Bab 2](../tutorial/02-models-and-migrations.md#apa-itu-model))

**`NULL` / nullable**
:   `NULL` adalah "tidak ada nilai" di database. Kolom yang **nullable** boleh berisi `NULL`; `nullable=False` membuat nilainya wajib diisi.

**ORM**
:   Object-Relational Mapper: library yang membuatmu bisa mengolah baris database sebagai object di bahasa pemrogramanmu. ([Beranda](../index.md))

**Placeholder**
:   Tanda `?` (atau `$1`, `%s`) di dalam SQL yang mewakili nilai yang dikirim terpisah, sehingga mencegah SQL injection. ([Bab 3](../tutorial/03-crud.md#mengubah))

**Primary key**
:   Kolom yang mengenali setiap baris, biasanya `id`, yang nilainya diberikan database.

**Query**
:   Pertanyaan ke database. Di LunarPhaseORM, object yang disusun dengan `where()`, `order_by()`, dan seterusnya, yang dijalankan saat kamu meng-`await`-nya. ([Bab 4](../tutorial/04-finding-data.md))

**Read replica**
:   Salinan database yang mengikuti database utama dan menjawab pembacaan. ([Bab 10](../tutorial/10-production.md#saat-aplikasi-tumbuh-read-replica))

**Relasi** (relation)
:   Hubungan antar model, seperti penulis sebuah postingan atau postingan-postingan seorang penulis. ([Bab 5](../tutorial/05-relations.md))

**Savepoint**
:   Titik di dalam sebuah transaksi yang bisa di-rollback sendiri; dibuat oleh transaksi di dalam transaksi lain.

**Schema**
:   Struktur sebuah database: tabel, kolom, index, dan foreign key-nya.

**Seeder**
:   Class yang mengisi database dengan data, dijalankan dengan `lunarphase db:seed`. ([Bab 9](../tutorial/09-testing.md#seeder))

**Sibling loading**
:   Ketika sebuah relasi dipakai pada satu object dari hasil query, relasi itu dimuat untuk semua object di hasil tersebut dengan satu query. ([Bab 5](../tutorial/05-relations.md#masalah-n1-dan-kenapa-kamu-tidak-mengalaminya))

**SQL**
:   Bahasa yang dimengerti database. LunarPhaseORM menuliskannya untukmu.

**SQL injection**
:   Celah keamanan di mana input dari pengguna dianggap sebagai SQL. Placeholder mencegahnya.

**Tabel** (table)
:   Kumpulan baris bernama dengan kolom-kolom yang sama, seperti spreadsheet.

**Tabel penghubung** (link table, pivot table)
:   Tabel yang baris-barisnya menghubungkan dua tabel lain, dibutuhkan untuk relasi many-to-many, misalnya `post_tags`. ([Bab 6](../tutorial/06-changing-models.md#apa-yang-kita-tambahkan))

**Transaksi** (transaction)
:   Sekelompok perintah yang disimpan bersama-sama, atau tidak sama sekali. ([Bab 7](../tutorial/07-transactions.md))

**Unit of Work**
:   Object yang melacak object-object yang kamu muat dan ubah, lalu menyimpan setiap perubahan dalam satu transaksi di akhir. ([Bab 7](../tutorial/07-transactions.md#unit-of-work-menyimpan-untukmu))
