import asyncio

from lunarphase import create_engine

from models import Author, Post
from sample_data import add_sample_data


async def main():
    async with create_engine("sqlite:///blog.db") as engine:
        await add_sample_data()

        # --8<-- [start:belongs_to]
        post = await Post.where(Post.title == "Just for Fun").first()
        print("author_id:", post.author_id)
        author = await post.author
        print(f"'{post.title}' was written by {author.name}")
        # --8<-- [end:belongs_to]

        # --8<-- [start:has_many]
        ada = await Author.where(Author.name == "Ada Lovelace").first()
        posts = await ada.posts
        print("Ada's posts:", [post.title for post in posts])
        # --8<-- [end:has_many]

        # --8<-- [start:loop]
        engine.echo = True
        authors = await Author.query().order_by("id").all()
        for author in authors:
            posts = await author.posts
            print(f"{author.name} wrote {len(posts)} posts")
        engine.echo = False
        # --8<-- [end:loop]

        # --8<-- [start:eager]
        engine.echo = True
        posts = await Post.with_relations("author").where(published=True).order_by("id").all()
        engine.echo = False
        for post in posts:
            author = await post.author
            print(f"{post.title} - by {author.name}")
        # --8<-- [end:eager]

        # --8<-- [start:cache]
        grace = authors[1]
        print("Grace's posts:", len(await grace.posts))
        await Post.create(title="Nanoseconds", published=True, author_id=grace.id)
        print("After adding one:", len(await grace.posts))
        grace.clear_relation_cache("posts")
        print("After clearing the cache:", len(await grace.posts))
        # --8<-- [end:cache]


asyncio.run(main())
