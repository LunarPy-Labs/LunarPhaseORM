# 9. Testing dan data contoh

!!! abstract "Di bab ini"

    - Membuat data demo dan data test dengan **factory**
    - Mengisi database dengan satu perintah memakai **seeder**
    - Menulis test otomatis untuk API dengan **pytest**
    - Memberi test-test itu database-nya sendiri

---

## Kenapa test otomatis?

Setiap perubahan pada program bisa merusak sesuatu yang tadinya berjalan. Memeriksa semuanya secara manual setelah setiap perubahan memakan waktu lama, dan pasti ada yang terlupa. **Test otomatis** adalah program kecil yang memakai kodemu dan memeriksa hasilnya; test berjalan dalam hitungan detik, sesering yang kamu mau.

Test butuh data, begitu juga development. Paruh pertama bab ini membuat data itu mudah dibuat; paruh keduanya menulis test-nya.

## Factory

**Factory** membuat object dari satu model dengan nilai yang sudah disiapkan, jadi kamu hanya menulis nilai yang penting untuk kasus yang sedang diuji. Buat `factories.py`:

```python title="factories.py"
--8<-- "docs_src/tutorial/blog/factories.py"
```

- `class AuthorFactory(Factory[Author])` dengan `model = Author` membuat factory untuk penulis.
- `definition(self, n)` mengembalikan nilai-nilai untuk object baru. `n` menghitung 1, 2, 3, ... untuk setiap model, jadi `author1@example.com`, `author2@example.com`, dan seterusnya tidak pernah bentrok dengan aturan `unique` di `email`.
- `"author_id": AuthorFactory` berarti "buat penulis baru dulu, lalu pakai `id`-nya".

Program `factories_demo.py` memperlihatkan apa yang dilakukan factory. Mulai dari database kosong dengan `lunarphase fresh --force`; file lengkapnya ada [di bawah](#demo-lengkapnya).

### Membuat tanpa menyimpan: `make()`

```python
--8<-- "docs_src/tutorial/blog/factories_demo.py:make"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/factories-demo.txt:1:1"
```

`make()` membuat object-nya tapi tidak menyimpannya, jadi object itu belum punya `id`.

### Membuat dan menyimpan: `create()`

```python
--8<-- "docs_src/tutorial/blog/factories_demo.py:create"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/factories-demo.txt:2:3"
```

- `create()` membuat **dan** menyimpan.
- Nilai yang kamu berikan menggantikan nilai dari `definition()`: `name="Ada Lovelace"`. Nilai lainnya tetap dari factory.
- `make()` sudah memakai nomor 1, jadi `create()` mendapat 2 dan 3. Setiap object yang dibuat factory mengambil nomor berikutnya, termasuk yang tidak disimpan.

### Banyak sekaligus: `create_many()`

```python
--8<-- "docs_src/tutorial/blog/factories_demo.py:many"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/factories-demo.txt:4:7"
```

- `create_many(3)` membuat tiga postingan dalam satu transaksi. Definisi setiap postingan berisi `"author_id": AuthorFactory`, jadi masing-masing mendapat penulis baru (3, 4, dan 5).
- `create_many(2, author_id=ada.id)` memberi postingan-postingan itu seorang penulis, jadi tidak ada penulis baru yang dibuat.

### Demo lengkapnya

??? example "factories_demo.py"

    ```python title="factories_demo.py"
    --8<-- "docs_src/tutorial/blog/factories_demo.py"
    ```

```bash
lunarphase fresh --force
python factories_demo.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/factories-demo.txt"
```

## Seeder

**Seeder** mengisi database dengan data, misalnya supaya setiap developer di sebuah tim memulai dengan blog demo yang sama. Buat satu dengan perintah `lunarphase`:

```bash
lunarphase make:seeder DatabaseSeeder
```

```text title="Output"
--8<-- "docs_src/tutorial/output/make-seeder.txt"
```

```python title="seeders/database_seeder.py (hasil generate)"
--8<-- "docs_src/tutorial/output/seeder-template.py.txt"
```

`DatabaseSeeder` adalah seeder yang dijalankan `lunarphase db:seed`. Di proyek besar, seeder ini memanggil seeder lain, satu per topik; untuk blog, satu saja cukup. Ganti isi file-nya dengan:

```python title="seeders/database_seeder.py"
--8<-- "docs_src/tutorial/seeders/database_seeder.py"
```

Seeder ini membuat tiga tag, lalu tiga penulis yang masing-masing punya dua postingan, dan menghubungkan setiap postingan dengan dua tag pertama. Jalankan:

```bash
lunarphase db:seed
```

```text title="Output"
--8<-- "docs_src/tutorial/output/db-seed.txt"
```

Seeding berjalan dalam **satu transaksi**: kalau sebuah seeder gagal di tengah jalan, semua yang sudah ditulisnya di-rollback, dan database kembali seperti semula.

Cara tercepat mendapat database development yang bersih adalah membangun ulang dan mengisinya dengan satu perintah:

```bash
lunarphase fresh --force --seed
```

```text title="Output"
--8<-- "docs_src/tutorial/output/fresh-seed.txt"
```

## Test otomatis dengan pytest

Instal alat-alat testing-nya:

```bash
pip install pytest pytest-asyncio httpx
```

- **pytest** menemukan dan menjalankan test-test-mu, lalu melaporkan mana yang gagal.
- **pytest-asyncio** membuat test bisa ditulis sebagai `async def`, sehingga bisa memakai `await`.
- **httpx** mengirim request langsung ke API di dalam test, tanpa menjalankan server.

Tambahkan tiga file ke proyek:

```text
blog/
├── pytest.ini
└── tests/
    ├── conftest.py
    └── test_api.py
```

### `pytest.ini`: pengaturan

```ini title="pytest.ini"
--8<-- "docs_src/tutorial/tests_project/pytest.ini"
```

- `asyncio_mode = auto` menjalankan setiap test `async def` dengan pytest-asyncio, tanpa decorator di setiap test.
- `asyncio_default_fixture_loop_scope = function` memberi setiap test event loop baru, yang memang default-nya; menuliskannya mencegah sebuah peringatan.
- `pythonpath = .` membuat test bisa meng-import `main`, `models`, dan `factories` dari folder proyek.

### `tests/conftest.py`: database untuk test

```python title="tests/conftest.py"
--8<-- "docs_src/tutorial/tests_project/tests/conftest.py"
```

- **Database terpisah.** Test membuat dan menghapus data sesukanya, jadi test tidak boleh menyentuh `blog.db`. `main.py` membuat engine-nya dari `LUNARPHASE_DATABASE_URL` (bab 8), jadi file ini mengisi variabel itu dengan `test.db` **sebelum** meng-import `main`.
- **`@pytest.fixture` `client`.** **Fixture** adalah sesuatu yang diminta test lewat namanya. Test dengan parameter `client` mendapat nilai yang di-`yield` function ini, dan kode setelah `yield` dijalankan ketika test selesai.
- **`MigrationRunner().fresh()`** melakukan di dalam kode apa yang dilakukan `lunarphase fresh`: menghapus semua tabel dan menjalankan migrasimu. Karena itu setiap test dimulai dengan tabel kosong yang strukturnya persis seperti hasil migrasimu.
- **`httpx.ASGITransport(app=main.app)`** menghubungkan client langsung ke aplikasi FastAPI, jadi request tidak pernah lewat jaringan.
- **`main.engine.disconnect()`** menutup database di akhir setiap test.

### `tests/test_api.py`: test-nya

```python title="tests/test_api.py"
--8<-- "docs_src/tutorial/tests_project/tests/test_api.py"
```

Setiap test adalah `async def` yang namanya diawali `test_`, dan meminta fixture `client`. Setiap test punya tiga bagian, dipisahkan baris kosong:

1. **Arrange (siapkan):** buat data yang dibutuhkan test, dengan factory.
2. **Act (lakukan):** kirim satu request.
3. **Assert (periksa):** periksa respons dan database-nya dengan `assert`. Kalau sebuah `assert` bernilai salah, test-nya gagal.

Yang diperiksa keempat test itu:

| Test | Memeriksa bahwa |
|---|---|
| `test_lists_only_published_posts` | `GET /posts` tidak menampilkan draft |
| `test_creates_a_post` | `POST /posts` menjawab `201` dan postingannya ada di database |
| `test_refuses_an_unknown_author` | `author_id` yang tidak dikenal memberi `404` dan tidak membuat apa pun |
| `test_patch_is_saved_without_save` | Unit of Work milik request menyimpan `PATCH` tanpa `save()` |

### Jalankan test-nya

```bash
pytest -q
```

```text title="Output"
--8<-- "docs_src/tutorial/output/pytest.txt"
```

Setiap titik adalah test yang lulus. Test yang gagal ditandai `F`, diikuti laporan berisi baris yang gagal dan nilai-nilai yang terlibat. `-q` (quiet) mempersingkat laporannya; tanpa itu, pytest juga mencetak versi Python dan plugin-mu.

!!! tip "Jangan masukkan file database ke git"

    `blog.db` dan `test.db` dibuat saat kode dijalankan; keduanya tidak perlu masuk version control. Tambahkan ke `.gitignore`:

    ```text title=".gitignore"
    *.db
    ```

## Kesalahan umum

??? failure "`ModuleNotFoundError: No module named 'main'` saat menjalankan pytest"

    pytest tidak bisa meng-import file-file proyekmu. Pastikan `pytest.ini` berisi `pythonpath = .` dan kamu menjalankan `pytest` di folder `blog`.

??? failure "Test-nya menghapus data di `blog.db`"

    `main.py` di-import sebelum `LUNARPHASE_DATABASE_URL` diisi `test.db`, jadi test memakai engine milik `blog.db`. Di `conftest.py`, baris `os.environ[...] = ...` harus berada sebelum `import main`. Pulihkan datanya dengan `lunarphase fresh --force --seed`.

??? failure "`async def functions are not natively supported`"

    pytest-asyncio belum terinstal, atau `asyncio_mode = auto` tidak ada di `pytest.ini`. Instal dengan `pip install pytest-asyncio` dan periksa file-nya.

??? failure "`UNIQUE constraint failed` di sebuah test"

    Sebuah test memberi nilai yang sama dua kali untuk field yang unik, misalnya `AuthorFactory.create(email="a@example.com")` di dalam loop. Biarkan factory yang memilih nilainya, atau berikan nilai yang berbeda setiap kali.

## Terbiasa dengan framework lain?

??? tip "Terbiasa dengan Laravel?"

    | Laravel | LunarPhaseORM |
    |---|---|
    | `Author::factory()->create()` | `await AuthorFactory.create()` |
    | `Author::factory()->count(3)->create()` | `await AuthorFactory.create_many(3)` |
    | `Author::factory()->make()` | `AuthorFactory.make()` |
    | `$this->faker->name()` | pakai [Faker](https://faker.readthedocs.io/) di dalam `definition()` |
    | `php artisan make:seeder`, `db:seed`, `migrate:fresh --seed` | `lunarphase make:seeder`, `db:seed`, `fresh --seed` |
    | trait `RefreshDatabase` | fixture yang memanggil `MigrationRunner().fresh()` |
    | `$this->postJson('/posts', [...])` | `await client.post("/posts", json={...})` |

??? tip "Terbiasa dengan Django atau SQLAlchemy?"

    - **Django:** `TestCase` membuatkan database test untukmu; di sini sebuah fixture yang melakukannya, dengan migrasimu. Factory bekerja seperti factory_boy, dan seeder menggantikan fixture yang dimuat dengan `loaddata`. Client httpx berperan seperti test `Client`.
    - **SQLAlchemy:** tidak ada setup test bawaan, jadi proyek-proyek sering menulis fixture session yang di-rollback setelah setiap test. Di sini fixture membangun ulang tabel dengan migrasimu, dan factory membuat baris-barisnya.

---

**Ringkasan:** kamu membuat data demo dan data test dengan factory (`make()`, `create()`, `create_many()`), mengisi database dengan seeder (`db:seed`, `fresh --seed`), dan menulis test API dengan pytest yang berjalan di database-nya sendiri, yang dibangun ulang dari migrasimu sebelum setiap test.

**Berikutnya:** [10. Menuju production](10-production.md), tempat blog pindah dari laptopmu ke server.
