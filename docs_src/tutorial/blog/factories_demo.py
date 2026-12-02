import asyncio

from lunarphase import create_engine

from factories import AuthorFactory, PostFactory


async def main():
    async with create_engine("sqlite:///blog.db"):
        # --8<-- [start:make]
        draft = AuthorFactory.make()
        print("make():", draft.name, draft.email, "- id:", draft.id)
        # --8<-- [end:make]

        # --8<-- [start:create]
        author = await AuthorFactory.create()
        print("create():", author.name, author.email, "- id:", author.id)

        ada = await AuthorFactory.create(name="Ada Lovelace")
        print("create(name=...):", ada.name, ada.email, "- id:", ada.id)
        # --8<-- [end:create]

        # --8<-- [start:many]
        posts = await PostFactory.create_many(3)
        for post in posts:
            print(f"{post.title} by author {post.author_id}")

        hers = await PostFactory.create_many(2, author_id=ada.id)
        print("Ada's posts:", [post.title for post in hers])
        # --8<-- [end:many]


asyncio.run(main())
