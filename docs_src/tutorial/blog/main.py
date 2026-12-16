import os
from typing import List

from fastapi import FastAPI

from lunarphase import create_engine
from lunarphase.integrations.fastapi import UnitOfWorkDep, get_or_404, setup

from models import Author, Post

# --8<-- [start:schemas]
PostOut = Post.to_pydantic()             # what the API returns
PostIn = Post.to_pydantic("create")      # what a client sends to create a post
PostPatch = Post.to_pydantic("update")   # what a client sends to change a post
# --8<-- [end:schemas]

# --8<-- [start:app]
engine = create_engine(os.environ.get("LUNARPHASE_DATABASE_URL", "sqlite:///blog.db"))
app = FastAPI(title="Blog API")
setup(app, engine)
# --8<-- [end:app]


# --8<-- [start:list]
@app.get("/posts", response_model=List[PostOut])
async def list_posts(page: int = 1):
    posts, total, pages = await Post.where(published=True).order_by("id").paginate(page=page, per_page=10)
    return posts
# --8<-- [end:list]


# --8<-- [start:get]
@app.get("/posts/{post_id}", response_model=PostOut)
async def get_post(post_id: int):
    return await get_or_404(Post, post_id)
# --8<-- [end:get]


# --8<-- [start:create]
@app.post("/posts", response_model=PostOut, status_code=201)
async def create_post(body: PostIn):
    await get_or_404(Author, body.author_id)
    return await Post.create(**body.model_dump())
# --8<-- [end:create]


# --8<-- [start:update]
@app.patch("/posts/{post_id}", response_model=PostOut)
async def update_post(post_id: int, body: PostPatch):
    post = await get_or_404(Post, post_id)
    for name, value in body.model_dump(exclude_unset=True).items():
        setattr(post, name, value)
    return post
# --8<-- [end:update]


# --8<-- [start:delete]
@app.delete("/posts/{post_id}", status_code=204)
async def delete_post(post_id: int, uow: UnitOfWorkDep):
    uow.register_deleted(await get_or_404(Post, post_id))
# --8<-- [end:delete]
