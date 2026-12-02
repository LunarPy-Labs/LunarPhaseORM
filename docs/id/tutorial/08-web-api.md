# 8. API web dengan FastAPI

!!! abstract "Di bab ini"

    - Apa itu API web
    - Membangun API untuk postingan: menampilkan daftar, membaca, membuat, mengubah, dan menghapus
    - Membuat format request dan respons dari model
    - Bagaimana setiap request mendapat Unit of Work-nya sendiri
    - Mencoba API-nya di browser

---

## Apa itu API web?

**API web** membuat program lain, seperti aplikasi mobile atau JavaScript di sebuah situs, bisa membaca dan mengubah datamu lewat internet. Program-program itu mengirim **request** dan menerima **respons**.

Sebuah request punya **method**, yang menyatakan apa yang dilakukan, dan **path**, yang menyatakan terhadap apa:

| Method | Artinya | Contoh |
|---|---|---|
| `GET` | membaca | `GET /posts/1`: postingan dengan id 1 |
| `POST` | membuat | `POST /posts`: postingan baru |
| `PATCH` | mengubah sebagian | `PATCH /posts/7`: ubah postingan 7 |
| `DELETE` | menghapus | `DELETE /posts/7` |

Sebuah respons punya **status code** dan biasanya **body** dalam JSON, format teks untuk data:

| Status | Artinya |
|---|---|
| `200` OK | ini yang kamu minta |
| `201` Created | item baru sudah dibuat |
| `204` No Content | selesai; tidak ada yang dikirim balik |
| `404` Not Found | item itu tidak ada |
| `422` Unprocessable Content | data yang kamu kirim tidak valid |
| `500` Internal Server Error | server gagal; terminalnya menampilkan error-nya |

## Instal FastAPI dan Uvicorn

```bash
pip install "lunarphase-orm[fastapi]" uvicorn
```

**FastAPI** adalah framework web yang kamu pakai untuk menulis API. **Uvicorn** adalah server yang menjalankannya.

## Siapkan datanya

API ini memakai `blog.db`. Mulai dari data contoh:

```bash
lunarphase fresh --force
python sample_data.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/sample-data.txt"
```

## Programnya

Buat `main.py`. Kita bahas bagian demi bagian; file lengkapnya ada [di bawah](#program-lengkapnya).

### Format request dan respons

```python
--8<-- "docs_src/tutorial/blog/main.py:schemas"
```

FastAPI menggambarkan data yang diterima dan dikembalikannya dengan class **Pydantic**. `to_pydantic()` membuatnya dari modelmu, jadi kamu tidak menulis field-nya dua kali:

| Class | Dipakai untuk | Field |
|---|---|---|
| `PostOut` | respons | `id`, `title`, `body`, `published`, `views`, `author_id` |
| `PostIn` | membuat | sama, tanpa `id` yang diberikan database; `title` dan `author_id` wajib |
| `PostPatch` | mengubah | sama, semuanya opsional, jadi client hanya mengirim yang berubah |

Relasi seperti `author` dan `tags` bukan field, jadi tidak ikut.

### Aplikasinya

```python
--8<-- "docs_src/tutorial/blog/main.py:app"
```

Engine membaca URL database dari environment variable yang sama dengan yang dipakai perintah `lunarphase`, yaitu `LUNARPHASE_DATABASE_URL`, dan memakai `blog.db` kalau variabel itu tidak ada. Dengan begitu satu pengaturan mengarahkan API dan perintahnya ke database yang sama; bab 9 dan 10 memanfaatkannya.

`setup(app, engine)` menghubungkan LunarPhaseORM dengan FastAPI:

- membuka koneksi database saat server mulai dan menutupnya saat server berhenti;
- memberi **setiap request Unit of Work-nya sendiri**, seperti di bab sebelumnya, dan melakukan commit sebelum respons dikirim.

### Daftar postingan yang sudah terbit

```python
--8<-- "docs_src/tutorial/blog/main.py:list"
```

`@app.get("/posts")` menghubungkan function ini dengan `GET /posts`. Parameter `page` diambil dari alamatnya (`/posts?page=2`) dan default-nya 1. `response_model=List[PostOut]` memberi tahu FastAPI untuk mengirim list postingan dalam format `PostOut`.

### Membaca satu postingan

```python
--8<-- "docs_src/tutorial/blog/main.py:get"
```

`{post_id}` di path menjadi parameter `post_id`, sudah diubah menjadi `int` untukmu. `get_or_404()` mengembalikan postingan dengan primary key itu, atau menghentikan request dengan respons `404` kalau tidak ada.

### Membuat postingan

```python
--8<-- "docs_src/tutorial/blog/main.py:create"
```

- `body: PostIn` membuat FastAPI membaca JSON di request dan memeriksanya dengan `PostIn`. Data yang tidak valid tidak pernah sampai ke function-mu: client mendapat `422` beserta penjelasannya.
- `get_or_404(Author, body.author_id)` menjawab `404` untuk penulis yang tidak ada. Tanpa ini, database akan menolak foreign key-nya dan client mendapat `500`.
- `Post.create()` langsung menyisipkan barisnya, jadi respons bisa menyertakan `id` yang baru.

### Mengubah postingan

```python
--8<-- "docs_src/tutorial/blog/main.py:update"
```

- `exclude_unset=True` hanya menyisakan field yang benar-benar dikirim client, jadi `{"published": true}` mengubah `published` dan tidak ada yang lain.
- **Tidak ada `save()`**. Postingan itu dimuat selama request, jadi Unit of Work milik request melacaknya dan menyimpan perubahannya sebelum respons dikirim.

### Menghapus postingan

```python
--8<-- "docs_src/tutorial/blog/main.py:delete"
```

`uow: UnitOfWorkDep` memberi function ini Unit of Work milik request. `register_deleted()` menandai postingannya, dan postingan itu dihapus ketika request di-commit. `status_code=204` berarti respons tidak punya body.

## Jalankan servernya

```bash
uvicorn main:app --reload
```

```text title="Output (diringkas)"
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
INFO:     Application startup complete.
```

- `main:app` berarti "object `app` di `main.py`".
- `--reload` menjalankan ulang server setiap kali kamu menyimpan file.
- Hentikan dengan ++ctrl+c++.

## Coba di browser

Buka **<http://127.0.0.1:8000/docs>**. FastAPI membuat halaman ini dari kodemu: semua path terdaftar di sana, lengkap dengan parameter dan formatnya.

Untuk mengirim request, klik sebuah path, lalu **Try it out**, isi parameter atau body-nya, dan klik **Execute**. Berikut request yang bisa dicoba, dengan urutan ini, beserta status code dan body yang seharusnya kamu lihat.

**1. Baca postingan 1:** `GET /posts/1`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:1:1"
```

**2. Baca postingan yang tidak ada:** `GET /posts/99`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:2:2"
```

**3. Buat postingan:** `POST /posts` dengan body `{"title": "Hello, API", "author_id": 1}`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:3:3"
```

Database memberinya `id` 7, dan nilai default mengisi `published` dan `views`.

**4. Buat postingan untuk penulis yang tidak ada:** `POST /posts` dengan `{"title": "Nobody wrote this", "author_id": 99}`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:4:4"
```

**5. Buat postingan tanpa judul:** `POST /posts` dengan `{"author_id": 1}`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:5:5"
```

Body-nya (tidak ditampilkan di sini) menjelaskan bahwa `title` tidak ada.

**6. Terbitkan postingan baru itu:** `PATCH /posts/7` dengan `{"published": true}`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:6:6"
```

**7. Tampilkan postingan yang sudah terbit:** `GET /posts`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:7:7"
```

Postingan 7 ada di daftar, jadi perubahan dari langkah 6 tersimpan tanpa `save()` sama sekali.

**8. Hapus:** `DELETE /posts/7`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:8:8"
```

**9. Baca lagi:** `GET /posts/7`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:9:9"
```

??? tip "Lebih suka terminal? Pakai curl"

    Di macOS dan Linux (di Windows, halaman `/docs` lebih mudah):

    ```bash
    curl http://127.0.0.1:8000/posts/1
    curl -X POST http://127.0.0.1:8000/posts -H "Content-Type: application/json" -d '{"title": "Hello, API", "author_id": 1}'
    curl -X PATCH http://127.0.0.1:8000/posts/7 -H "Content-Type: application/json" -d '{"published": true}'
    curl -X DELETE http://127.0.0.1:8000/posts/7
    ```

    curl mencetak body-nya. Tambahkan `-i` untuk melihat status code dan header-nya juga.

## Apa yang terjadi selama sebuah request

```text
request datang ──▶ setup() membuka Unit of Work untuk request ini
                   function-mu berjalan: memuat, membuat, mengubah, menghapus
                   Unit of Work menyimpan semua perubahan dalam satu transaksi
respons dikirim ◀── hanya setelah commit berhasil
```

- Unit of Work hanya melakukan commit untuk respons yang berhasil (status code di bawah 400). Kalau function-mu melempar error, seperti `404` dari `get_or_404()`, perubahan yang dilacaknya dibuang.
- `create()` dan `save()` langsung menulis, juga selama request; karena itu respons di langkah 3 sudah punya `id`. Baris seperti itu tetap ada walaupun request-nya gagal belakangan. Untuk menyisipkan baris hanya ketika seluruh request berhasil, daftarkan saja: `uow.register_new(Post(...))`.
- Kalau commit-nya sendiri gagal, client menerima `500`, bukan respons sukses untuk data yang tidak pernah tersimpan.

## Program lengkapnya

??? example "main.py"

    ```python title="main.py"
    --8<-- "docs_src/tutorial/blog/main.py"
    ```

## Kesalahan umum

??? failure "`ModuleNotFoundError: No module named 'fastapi'`"

    FastAPI belum terinstal di virtual environment yang aktif. Aktifkan (bab 1), lalu jalankan `pip install "lunarphase-orm[fastapi]" uvicorn`.

??? failure "`error while attempting to bind on address ... address already in use`"

    Ada program lain yang sudah memakai port 8000, mungkin Uvicorn lain yang lupa dihentikan. Hentikan program itu, atau pakai port lain: `uvicorn main:app --reload --port 8001`.

??? failure "API menjawab `500 Internal Server Error`"

    Terminal yang menjalankan Uvicorn menampilkan error-nya. Penyebab yang sering terjadi adalah database yang belum di-migrate (`no such table`); jalankan `lunarphase migrate`.

??? failure "Perubahan di sebuah request tidak tersimpan"

    Hanya object yang dimuat **selama** request yang dilacak. Muat object di dalam function endpoint; jangan simpan di variabel global antar request.

## Terbiasa dengan framework lain?

??? tip "Terbiasa dengan Laravel?"

    | Laravel | LunarPhaseORM + FastAPI |
    |---|---|
    | `Route::get('/posts/{id}', ...)` dan sebuah controller | `@app.get("/posts/{post_id}")` di sebuah function |
    | validasi Form Request | schema `PostIn` / `PostPatch` dari `to_pydantic()` |
    | API Resources | `response_model=PostOut` |
    | `Post::findOrFail($id)` | `await get_or_404(Post, post_id)` |
    | `php artisan serve` | `uvicorn main:app --reload` |

    Laravel tidak membungkus request dalam transaksi dengan sendirinya. Di sini, setiap request adalah satu Unit of Work yang commit sebelum respons dikirim.

??? tip "Terbiasa dengan Django atau SQLAlchemy?"

    - **Django:** schema yang dibuat otomatis menggantikan serializer Django REST Framework, dan `get_or_404()` adalah `get_object_or_404()`. Unit of Work per request mirip dengan `ATOMIC_REQUESTS = True`, ditambah menyimpan object yang berubah untukmu.
    - **SQLAlchemy:** daripada dependency `Depends(get_session)` dan `commit()` di setiap endpoint, `setup()` mengurus Unit of Work, yang mirip session, untuk semua request. Seperti SQLModel, model memberimu schema-nya.

---

**Ringkasan:** kamu membangun aplikasi FastAPI dengan schema dari modelmu, membaca baris dengan `get_or_404()`, membuat dan memvalidasi baris baru, mengubah baris tanpa memanggil `save()` berkat Unit of Work per request, menghapus baris dengan `register_deleted()`, dan mencoba semuanya dari browser.

**Berikutnya:** [9. Testing dan data contoh](09-testing.md), tempat API mendapat test otomatis. Untuk Litestar, Sanic, Starlette, dan opsi lainnya, lihat [Web Frameworks](../web-frameworks.md) (dalam bahasa Inggris).
