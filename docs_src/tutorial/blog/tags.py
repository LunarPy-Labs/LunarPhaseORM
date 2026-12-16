import asyncio

from lunarphase import create_engine

from models import Post, Tag
from sample_data import add_sample_data


async def main():
    async with create_engine("sqlite:///blog.db"):
        await add_sample_data()

        # --8<-- [start:views]
        bug = await Post.where(Post.title == "The First Computer Bug").first()
        print("Views:", bug.views)
        # --8<-- [end:views]

        # --8<-- [start:attach]
        history = await Tag.create(name="history")
        hardware = await Tag.create(name="hardware")
        languages = await Tag.create(name="languages")

        await bug.tags.attach(history, hardware)
        cobol = await Post.where(Post.title == "Why COBOL Reads Like English").first()
        await cobol.tags.attach(history, languages)

        print("Tags of the bug post:", [tag.name for tag in await bug.tags])
        # --8<-- [end:attach]

        # --8<-- [start:other_side]
        posts = await history.posts
        print("Posts tagged 'history':", [post.title for post in posts])
        # --8<-- [end:other_side]

        # --8<-- [start:sync]
        print("Linked again:", await bug.tags.attach(history))
        await bug.tags.detach(hardware)
        print("After detach:", [tag.name for tag in await bug.tags])

        changes = await bug.tags.sync([languages, hardware])
        print("sync() changes:", changes)
        print("After sync:", [tag.name for tag in await bug.tags])
        # --8<-- [end:sync]

        # --8<-- [start:update]
        await Post.where(Post.id == bug.id).update(views=Post.views + 1)
        print("Object in memory:", bug.views)
        bug = await Post.where(Post.id == bug.id).first()
        print("Loaded again:", bug.views)
        # --8<-- [end:update]


asyncio.run(main())
