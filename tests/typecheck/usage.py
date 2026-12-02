"""Checked by mypy in CI, never run: the types the public API gives to user code.

`mypy lunarphase tests/typecheck` must pass. Each assert_type pins what an
editor or type checker infers for typical code.
"""
from typing import Any, Dict, List, Optional, Tuple

from typing_extensions import assert_type

from lunarphase import (
    CompoundQuery,
    Count,
    DatabaseEngine,
    Factory,
    ForeignKeyField,
    IntegerField,
    Model,
    QueryBuilder,
    SoftDeletes,
    StringField,
    UnitOfWork,
    create_engine,
)


class Author(Model):
    name = StringField(nullable=False)


class Post(Model):
    author_id = ForeignKeyField(Author, on_delete="CASCADE")
    title = StringField()
    views = IntegerField(default=0)


class AuthorFactory(Factory[Author]):
    model = Author

    def definition(self, n: int) -> Dict[str, Any]:
        return {"name": f"Author {n}"}


class Comment(SoftDeletes):
    body = StringField()

    async def after_create(self) -> None:
        pass


async def usage() -> None:
    engine = create_engine("sqlite:///:memory:", echo=True)
    assert_type(engine, DatabaseEngine)
    pooled = create_engine("postgresql://db/app", pool_size=5, pool_recycle=60.0, replicas=["postgresql://r/app"])
    assert_type(pooled.replicas, Tuple[DatabaseEngine, ...])
    async with pooled.primary():
        pass

    query = Post.where(Post.views > 10).order_by("title", nulls="last").limit(5)
    assert_type(query, QueryBuilder[Post])
    assert_type(await query.all(), List[Post])
    assert_type(await query.first(), Optional[Post])
    assert_type(await Post.all(), List[Post])
    assert_type(await Post.first(), Optional[Post])
    assert_type(await query.count(), int)
    assert_type(await query.exists(), bool)
    assert_type(await query.values(Post.title, Count()), List[Dict[str, Any]])
    assert_type(await Post.query().update(views=Post.views + 1), int)

    post = await Post.create(author_id=1, title="Hello")
    assert_type(post, Post)
    assert_type(await post.save(), bool)
    assert_type(await Post.bulk_create([{"author_id": 1, "title": "x"}]), List[Post])
    assert_type(await Post.bulk_update([post]), int)
    assert_type(await Post.raw("SELECT * FROM posts"), List[Post])
    assert_type(Post.where(id=1).union(Post.where(id=2)), CompoundQuery[Post])

    assert_type(Comment.with_trashed(), QueryBuilder[Comment])
    assert_type(await Comment.only_trashed().all(), List[Comment])
    comment = await Comment.create(body="hi")
    assert_type(comment.trashed, bool)
    assert_type(await comment.restore(), bool)
    assert_type(await Comment.where(id=1).force_delete(), int)

    assert_type(AuthorFactory.make(), Author)
    assert_type(await AuthorFactory.create(name="Ada"), Author)
    assert_type(await AuthorFactory.create_many(3), List[Author])

    async with engine.transaction(savepoint=False):
        pass

    async with UnitOfWork().begin() as uow:
        assert_type(uow, UnitOfWork)
