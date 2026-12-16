# Framework web

Panduan ini menghubungkan LunarPhaseORM dengan FastAPI, Litestar, Sanic, Starlette, dan framework ASGI lainnya, lalu menjelaskan dengan tepat kapan perubahan di setiap request disimpan.

!!! tip "Baru mengenal LunarPhaseORM?"

    [Bab 8](tutorial/08-web-api.md) di tutorial membangun aplikasi FastAPI langkah demi langkah, dan [bab 9](tutorial/09-testing.md) mengujinya.

---

LunarPhaseORM memberi setiap request HTTP `UnitOfWork`-nya sendiri. Di dalam satu request:

- semua query memakai satu identity map yang sama, jadi setiap baris adalah satu object;
- instance yang dimuat selama request dilacak, dan perubahannya disimpan tanpa memanggil `save()`;
- semua perubahan yang dilacak ditulis dalam **satu transaksi, sebelum respons dikirim**. Kalau commit itu gagal, client menerima error 500, bukan respons sukses untuk data yang tidak pernah tersimpan.

| Integrasi | Status |
|---|---|
| FastAPI | `setup(app)`: `pip install "lunarphase-orm[fastapi]"` |
| Starlette dan framework ASGI apa pun | `UnitOfWorkMiddleware` (tanpa dependency tambahan) |
| Litestar | `LunarPhasePlugin`: `pip install "lunarphase-orm[litestar]"` |
| Sanic | `setup(app)`: `pip install "lunarphase-orm[sanic]"` |

Lihat [Model dan field](models-and-fields.md#pydantic-schemas-to_pydantic) untuk schema request dan respons yang dibuat dengan `Model.to_pydantic()`.

### Versi yang didukung {#supported-versions}

Ini adalah versi paling lama yang dipakai untuk menjalankan test suite (di Python 3.9). Secara default, extras menginstal versi yang lebih baru.

| Package | Minimum | Catatan |
|---|---|---|
| Pydantic | 2.0 | untuk `Model.to_pydantic()` |
| FastAPI | 0.100 | dengan Starlette 0.27 |
| Starlette / ASGI biasa | 0.27 | `UnitOfWorkMiddleware` sendiri tidak punya dependency |
| Litestar | 2.19 | rilis 2.x sebelumnya gagal di-import dengan `anyio` versi sekarang; kalau Pydantic terinstal, Litestar butuh Pydantic 2.5+ |
| Sanic | 24.6 | rilis sebelumnya tidak menyelesaikan respons streaming di mode ASGI |

---

## FastAPI {#fastapi}

```python
from typing import List

from fastapi import FastAPI

from lunarphase import BooleanField, Model, StringField, create_engine
from lunarphase.integrations.fastapi import UnitOfWorkDep, get_or_404, setup


class Author(Model):
    name = StringField(nullable=False)
    email = StringField()
    active = BooleanField(nullable=False, default=True)


AuthorOut = Author.to_pydantic()            # responses
AuthorIn = Author.to_pydantic("create")     # POST bodies (no id)
AuthorPatch = Author.to_pydantic("update")  # PATCH bodies (every field optional)

engine = create_engine("postgresql://app:secret@localhost/app")
app = FastAPI()
setup(app, engine)   # one UnitOfWork per request; connects the engine at startup


@app.get("/authors", response_model=List[AuthorOut])
async def list_authors(limit: int = 20):
    return await Author.query().order_by("id").limit(limit).all()


@app.post("/authors", response_model=AuthorOut, status_code=201)
async def create_author(body: AuthorIn):
    return await Author.create(**body.model_dump())   # inserted now, so the response has the id


@app.patch("/authors/{author_id}", response_model=AuthorOut)
async def update_author(author_id: int, body: AuthorPatch):
    author = await get_or_404(Author, author_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(author, key, value)
    return author   # no save(): committed before the response is sent


@app.delete("/authors/{author_id}", status_code=204)
async def delete_author(author_id: int, uow: UnitOfWorkDep):
    uow.register_deleted(await get_or_404(Author, author_id))
```

Versi lengkap yang bisa langsung dijalankan ada di [`examples/fastapi_app.py`](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/examples/fastapi_app.py) (`uvicorn examples.fastapi_app:app`).

- `setup(app, engine=None, *, commit_on=..., manage_engine=True)` menambahkan `UnitOfWorkMiddleware` dan membungkus lifespan aplikasi. Engine terhubung ke database sebelum lifespan milikmu dimulai, jadi kode startup sudah bisa menjalankan query, dan koneksinya ditutup setelah lifespan-mu selesai. Berikan `manage_engine=False` kalau kamu ingin menghubungkannya sendiri. Panggil `setup()` sebelum aplikasi dimulai.
- `UnitOfWorkDep` (atau `Depends(get_unit_of_work)`) adalah `UnitOfWork` milik request, untuk `register_new()` / `register_deleted()`.
- `get_or_404(Model, pk)` mengembalikan barisnya, atau melempar `HTTPException(404)` (`"Author not found"`).
- `response_model=Author.to_pydantic()` memvalidasi instance model secara langsung; nama schema default-nya di dokumen OpenAPI adalah `Author`, `AuthorCreate`, dan `AuthorUpdate`.
- Body respons dibuat sebelum commit, dari nilai-nilai yang akan di-commit. Kalau commit-nya gagal, client mendapat 500 sebagai gantinya.

---

## Litestar {#litestar}

```python
from typing import List

from litestar import Litestar, delete, get, patch

from lunarphase.core.uow import UnitOfWork
from lunarphase.integrations.litestar import LunarPhasePlugin, get_or_404

AuthorOut = Author.to_pydantic()
AuthorPatch = Author.to_pydantic("update")


@get("/authors")
async def list_authors() -> List[AuthorOut]:
    return await Author.query().order_by("id").all()   # model instances serialize directly


@patch("/authors/{author_id:int}")
async def update_author(author_id: int, data: AuthorPatch) -> AuthorOut:
    author = await get_or_404(Author, author_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(author, key, value)
    return author   # no save(): committed before the response is sent


@delete("/authors/{author_id:int}")
async def delete_author(author_id: int, uow: UnitOfWork) -> None:
    uow.register_deleted(await get_or_404(Author, author_id))


app = Litestar([list_authors, update_author, delete_author], plugins=[LunarPhasePlugin(engine)])
```

`LunarPhasePlugin(engine=None, *, commit_on=..., manage_engine=True, dependency_key="uow")`:

- menambahkan `UnitOfWorkMiddleware` sebagai middleware paling luar;
- menyediakan unit of work milik request sebagai dependency `uow` (`dependency_key=` mengganti namanya, `None` meniadakannya);
- membuat handler bisa mengembalikan instance model dan list berisi instance model; keduanya di-serialize menjadi nilai field-nya. Beri handler anotasi berupa schema `to_pydantic()` (`-> AuthorOut`) supaya respons-nya terdokumentasi di OpenAPI;
- menghubungkan engine sebelum lifespan manager dan hook `on_startup` milik aplikasi, dan memutusnya setelah hook `on_shutdown` (`manage_engine=False` kalau kamu ingin mengelolanya sendiri).

`get_or_404(Model, pk)` melempar `NotFoundException` milik Litestar. Rilis Litestar terbaru lebih menyukai penanda parameter yang eksplisit (`FromPath`, `JSONBody`, ...) dan memberi peringatan untuk gaya yang disimpulkan otomatis seperti di atas; keduanya berjalan dengan plugin ini.

---

## Sanic {#sanic}

```python
from sanic import Sanic, empty, json

from lunarphase.integrations.sanic import get_or_404, setup

app = Sanic("authors")
setup(app, engine)   # one UnitOfWork per request; connects the engine in every worker

AuthorOut = Author.to_pydantic()


@app.patch("/authors/<author_id:int>")
async def update_author(request, author_id: int):
    author = await get_or_404(Author, author_id)
    author.name = request.json["name"]   # no save(): committed before the response is sent
    return json(AuthorOut.model_validate(author).model_dump(mode="json"))


@app.delete("/authors/<author_id:int>")
async def delete_author(request, author_id: int):
    request.ctx.uow.register_deleted(await get_or_404(Author, author_id))
    return empty()   # 204
```

`setup(app, engine=None, *, commit_on=..., manage_engine=True)`:

- memulai unit of work di request middleware yang berjalan sebelum middleware-mu, dan melakukan commit di response middleware yang berjalan setelah middleware-mu, sebelum apa pun dikirim;
- kalau commit gagal, respons diganti dengan respons error aplikasi untuk exception itu: 500 yang dicatat di log, atau apa pun yang dikembalikan exception handler yang didaftarkan untuknya (misalnya `@app.exception(IntegrityError)` yang menjawab 409). Sanic sendiri hanya akan mencatat error yang muncul di response middleware ke log, lalu tetap mengirim respons aslinya;
- unit of work milik request ada di `request.ctx.uow` (atau `current_unit_of_work()`);
- menghubungkan engine sebelum server mulai dan memutusnya setelah server berhenti, di setiap proses worker. Request WebSocket tidak mendapat unit of work.

`get_or_404(Model, pk)` melempar `NotFound` milik Sanic.

---

## Starlette (dan framework ASGI lainnya) {#starlette-and-other-asgi-frameworks}

```python
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.routing import Route

from lunarphase import create_engine
from lunarphase.integrations.asgi import UnitOfWorkMiddleware, engine_lifespan

engine = create_engine("postgresql://app:secret@localhost/app")


async def rename_author(request):
    author = await Author.where(id=request.path_params["id"]).first()
    if author is None:
        raise HTTPException(404)
    author.name = (await request.json())["name"]   # no save(): committed before the response
    return JSONResponse({"id": author.id, "name": author.name})


app = Starlette(
    routes=[Route("/authors/{id:int}", rename_author, methods=["PATCH"])],
    middleware=[Middleware(UnitOfWorkMiddleware)],
    lifespan=engine_lifespan(engine),   # connect at startup, disconnect at shutdown
)
```

`UnitOfWorkMiddleware` adalah ASGI biasa, jadi bisa juga membungkus aplikasi ASGI lain apa pun: `app = UnitOfWorkMiddleware(app)`.

---

## Kapan perubahan di-commit {#when-changes-are-committed}

| Request-nya... | Hasil |
|---|---|
| mengembalikan respons dengan status < 400 | perubahan yang dilacak di-commit sebelum respons dikirim |
| mengembalikan respons 4xx / 5xx (termasuk `HTTPException`) | perubahan yang dilacak dibuang, juga di memori |
| melempar exception | perubahan yang dilacak dibuang |
| gagal commit (misalnya karena melanggar constraint) | tidak ada yang ditulis; client mendapat 500, bukan respons dari handler, dan error-nya dilempar ulang supaya server mencatatnya di log (Sanic: lihat di atas) |

- **Dilacak**: perubahan atribut pada instance yang dimuat selama request, ditambah object yang diberikan ke `current_unit_of_work().register_new()` / `.register_deleted()`.
- **Langsung**: `save()`, `create()`, `delete()`, dan `query.update()` / `.delete()` langsung menulis, sama seperti di luar request, dan tidak dibatalkan oleh respons error. Bungkus beberapa di antaranya dengan `async with engine.transaction():` kalau semuanya harus berhasil atau gagal bersama-sama.
- **Setelah respons mulai dikirim**: perubahan yang dibuat saat streaming body atau di background task Starlette di-commit ketika aplikasi selesai menangani request itu.
- **Aturan commit**: `Middleware(UnitOfWorkMiddleware, commit_on=lambda status: status < 500)` juga melakukan commit untuk respons 4xx.
- **Engine**: middleware memakai engine dari `create_engine()`; berikan `engine=` untuk memakai engine lain.
- **WebSocket dan event lifespan** diteruskan tanpa unit of work. Di handler WebSocket, pakai `async with UnitOfWork().begin():` di sekitar setiap unit of work.
- `current_unit_of_work()` (dari `lunarphase.core.uow`) mengembalikan unit of work milik request. Request yang berjalan bersamaan tidak pernah berbagi unit of work yang sama.

## Biaya performa {#cost}

- Request yang tidak mengubah apa pun tidak membuka transaksi.
- Middleware ini menambah sekitar 12 µs per request.
- Setiap instance yang dimuat dalam sebuah request diperiksa perubahannya ketika respons mulai dikirim dan sekali lagi ketika request selesai, sekitar 0,5 µs per instance setiap kali. Di SQLite, endpoint yang memuat 20.000 baris butuh 76 ms, bukan 51 ms (sebelum baris-barisnya di-serialize).
