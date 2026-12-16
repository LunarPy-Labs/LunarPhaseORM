"""A CRUD API with FastAPI and LunarPhaseORM.

Run it::

    pip install "lunarphase-orm[fastapi]" uvicorn
    uvicorn examples.fastapi_app:app --reload

then open http://127.0.0.1:8000/docs. Set DATABASE_URL to use a real
database, e.g. ``postgresql://user:pass@localhost/app``.
"""
import os
from contextlib import asynccontextmanager
from typing import List

from fastapi import FastAPI, Query

from lunarphase import BooleanField, Model, StringField, create_engine
from lunarphase.integrations.fastapi import UnitOfWorkDep, get_or_404, setup
from lunarphase.migrations.diff import MigrationDiff


class Author(Model):
    __tablename__ = "example_authors"
    name = StringField(nullable=False)
    email = StringField()
    active = BooleanField(nullable=False, default=True)


# Request and response bodies generated from the model.
AuthorOut = Author.to_pydantic()            # every field
AuthorIn = Author.to_pydantic("create")     # no id: the database generates it
AuthorPatch = Author.to_pydantic("update")  # every field optional

engine = create_engine(os.environ.get("DATABASE_URL", "sqlite:///:memory:"))


@asynccontextmanager
async def create_tables(app: FastAPI):
    # For the example only; real applications run `lunarphase migrate`.
    for sql in (await MigrationDiff.generate_diff([Author]))[0]:
        await engine.execute(sql)
    yield


app = FastAPI(title="Authors API", lifespan=create_tables)
setup(app, engine)  # one UnitOfWork per request; connects the engine before create_tables runs


@app.get("/authors", response_model=List[AuthorOut])
async def list_authors(
    active: bool = True,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    return await Author.where(active=active).order_by("id").limit(limit).offset(offset).all()


@app.get("/authors/{author_id}", response_model=AuthorOut)
async def get_author(author_id: int):
    return await get_or_404(Author, author_id)


@app.post("/authors", response_model=AuthorOut, status_code=201)
async def create_author(body: AuthorIn):
    # create() inserts right away, so the response can include the new id.
    return await Author.create(**body.model_dump())


@app.patch("/authors/{author_id}", response_model=AuthorOut)
async def update_author(author_id: int, body: AuthorPatch):
    author = await get_or_404(Author, author_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(author, key, value)
    return author  # no save(): the request's unit of work commits it before responding


@app.delete("/authors/{author_id}", status_code=204)
async def delete_author(author_id: int, uow: UnitOfWorkDep):
    uow.register_deleted(await get_or_404(Author, author_id))  # deleted when the request commits
