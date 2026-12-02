import asyncio

from lunarphase import UnitOfWork, create_engine

from models import Author, Post
from sample_data import add_sample_data


# --8<-- [start:hand_over]
async def hand_over(engine, leaving, successor, fail=False):
    """Give all posts of `leaving` to `successor`, then delete `leaving`."""
    async with engine.transaction():
        moved = await Post.where(Post.author_id == leaving.id).update(author_id=successor.id)
        print("Moved", moved, "posts")
        if fail:
            raise RuntimeError("the server crashed")
        await leaving.delete()
# --8<-- [end:hand_over]


async def main():
    async with create_engine("sqlite:///blog.db") as engine:
        await add_sample_data()
        linus = await Author.where(Author.name == "Linus Torvalds").first()
        grace = await Author.where(Author.name == "Grace Hopper").first()

        # --8<-- [start:failed]
        engine.echo = True
        try:
            await hand_over(engine, linus, grace, fail=True)
        except RuntimeError as error:
            print("Error:", error)
        engine.echo = False

        print("Linus still has", await Post.where(Post.author_id == linus.id).count(), "posts")
        print("Authors:", await Author.query().count())
        # --8<-- [end:failed]

        # --8<-- [start:succeeded]
        await hand_over(engine, linus, grace)
        print("Grace now has", await Post.where(Post.author_id == grace.id).count(), "posts")
        print("Authors:", await Author.query().count())
        # --8<-- [end:succeeded]

        # --8<-- [start:uow]
        engine.echo = True
        async with UnitOfWork().begin():
            drafts = await Post.where(published=False).all()
            for post in drafts:
                post.published = True
        engine.echo = False
        print("Drafts left:", await Post.where(published=False).count())
        # --8<-- [end:uow]

        # --8<-- [start:identity]
        async with UnitOfWork().begin():
            first = await Post.where(Post.id == 1).first()
            same = await Post.where(Post.title == first.title).first()
            print("Same object?", first is same)
        # --8<-- [end:identity]

        # --8<-- [start:rollback]
        try:
            async with UnitOfWork().begin():
                post = await Post.where(Post.id == 1).first()
                post.title = "A title that is never saved"
                raise ValueError("invalid input")
        except ValueError as error:
            print("Error:", error)
        print("Title in memory:", post.title)
        print("Title in the database:", (await Post.where(Post.id == 1).first()).title)
        # --8<-- [end:rollback]


asyncio.run(main())
