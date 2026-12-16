"""Smoke test for an installed lunarphase-orm distribution.

Used by the release workflow to check that a built wheel installs and works,
including its Rust extension, on a clean interpreter.
"""
import asyncio
import sys

import lunarphase
from lunarphase import HasMany, IntegerField, JSONField, Model, StringField, create_engine
from lunarphase._rust import rust_attr

HAS_RUST_CORE = rust_attr("SchemaDiffEngine") is not None


class Author(Model):
    __tablename__ = "authors"
    name = StringField(nullable=False)
    meta = JSONField()
    posts = HasMany(lambda: Post, foreign_key="author_id")


class Post(Model):
    __tablename__ = "posts"
    title = StringField()
    author_id = IntegerField()


async def main() -> None:
    async with create_engine("sqlite:///:memory:") as engine:
        await engine.execute(
            "CREATE TABLE authors (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, meta JSON)"
        )
        await engine.execute(
            "CREATE TABLE posts (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, author_id INTEGER)"
        )
        author = await Author.create(name="Ada", meta={"langs": ["python", "rust"]})
        await Post.create(title="Hello", author_id=author.id)

        loaded = (await Author.with_relations("posts").all())[0]
        assert loaded.meta == {"langs": ["python", "rust"]}, loaded.meta
        assert [p.title for p in await loaded.posts] == ["Hello"]

        loaded.name = "Ada L."
        assert loaded.get_dirty_changes() == {"name": "Ada L."}
        assert await loaded.save() is True


if __name__ == "__main__":
    if not HAS_RUST_CORE:
        sys.exit("Rust extension (_lunarphase_rs) did not load")
    asyncio.run(main())
    print(f"lunarphase {lunarphase.__version__} OK (Rust core loaded, Python {sys.version.split()[0]})")
