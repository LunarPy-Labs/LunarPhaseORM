import asyncio

from lunarphase import create_engine

from models import Author


async def main():
    async with create_engine("sqlite:///blog.db") as engine:
        # --8<-- [start:create]
        ada = await Author.create(name="Ada Lovelace", email="ada@example.com")
        print("Created:", ada.id, ada.name)

        grace = Author(name="Grace Hopper", email="grace@example.com")
        print("Before save:", grace.id)
        await grace.save()
        print("After save:", grace.id)
        # --8<-- [end:create]

        # --8<-- [start:read]
        authors = await Author.all()
        print("All authors:", authors)
        for author in authors:
            print(f"- {author.id}: {author.name} <{author.email}>")

        found = await Author.where(Author.email == "grace@example.com").first()
        print("Found:", found.name)

        missing = await Author.where(Author.email == "nobody@example.com").first()
        print("Missing:", missing)
        # --8<-- [end:read]

        # --8<-- [start:update]
        grace.name = "Grace Brewster Hopper"
        print("Changed?", grace.is_dirty, grace.get_dirty_changes())

        engine.echo = True  # show the SQL of the next statements
        await grace.save()
        await grace.save()  # nothing changed since: no SQL at all
        engine.echo = False
        print("Changed?", grace.is_dirty)
        # --8<-- [end:update]

        # --8<-- [start:delete]
        await ada.delete()
        print("Authors left:", await Author.query().count())
        # --8<-- [end:delete]


asyncio.run(main())
