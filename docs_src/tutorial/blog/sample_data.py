import asyncio

from lunarphase import create_engine

from models import Author, Post


async def add_sample_data():
    ada = await Author.create(name="Ada Lovelace", email="ada@example.com")
    grace = await Author.create(name="Grace Hopper", email="grace@example.com")
    linus = await Author.create(name="Linus Torvalds", email="linus@example.com")

    await Post.create(title="Notes on the Analytical Engine", published=True, author_id=ada.id)
    await Post.create(title="Poetical Science", published=False, author_id=ada.id)
    await Post.create(title="The First Computer Bug", published=True, author_id=grace.id)
    await Post.create(title="Why COBOL Reads Like English", published=True, author_id=grace.id)
    await Post.create(title="Just for Fun", published=True, author_id=linus.id)
    await Post.create(title="Git Internals", published=False, author_id=linus.id)


async def main():
    async with create_engine("sqlite:///blog.db"):
        await add_sample_data()
    print("Sample data added.")


if __name__ == "__main__":
    asyncio.run(main())
