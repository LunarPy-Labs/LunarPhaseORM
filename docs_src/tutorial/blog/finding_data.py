import asyncio

from lunarphase import create_engine, or_

from models import Author, Post
from sample_data import add_sample_data


async def main():
    async with create_engine("sqlite:///blog.db"):
        await add_sample_data()

        # --8<-- [start:where]
        published = await Post.where(Post.published == True).all()
        print("Published:", [post.title for post in published])

        drafts = await Post.where(published=False).all()
        print("Drafts:", [post.title for post in drafts])
        # --8<-- [end:where]

        # --8<-- [start:and]
        grace = await Author.where(Author.name == "Grace Hopper").first()
        posts = await Post.where(Post.author_id == grace.id, Post.published == True).all()
        print("Grace's published posts:", [post.title for post in posts])
        # --8<-- [end:and]

        # --8<-- [start:or]
        posts = await Post.where(or_(Post.title.ilike("%bug%"), Post.title.ilike("%git%"))).all()
        print("About bugs or Git:", [post.title for post in posts])
        # --8<-- [end:or]

        # --8<-- [start:operators]
        early = await Post.where(Post.id <= 2).all()
        print("id <= 2:", [post.id for post in early])

        some = await Author.where(Author.name.in_(["Ada Lovelace", "Linus Torvalds"])).all()
        print("In a list:", [author.name for author in some])

        no_body = await Post.where(Post.body.is_null()).count()
        print("Posts without a body:", no_body)
        # --8<-- [end:operators]

        # --8<-- [start:order]
        posts = await Post.query().order_by("title").limit(3).all()
        print("First three by title:", [post.title for post in posts])

        newest = await Post.query().order_by("id", "desc").first()
        print("Newest post:", newest.title)
        # --8<-- [end:order]

        # --8<-- [start:count]
        print("Published count:", await Post.where(published=True).count())
        print("Any drafts?", await Post.where(published=False).exists())
        # --8<-- [end:count]

        # --8<-- [start:paginate]
        items, total, pages = await Post.query().order_by("id").paginate(page=2, per_page=4)
        print(f"Page 2 of {pages} ({total} posts):", [post.title for post in items])
        # --8<-- [end:paginate]

        # --8<-- [start:reuse]
        published = Post.where(published=True)
        newest_first = published.order_by("id", "desc")
        print("Published:", await published.count())
        print("Newest published:", (await newest_first.first()).title)
        # --8<-- [end:reuse]


asyncio.run(main())
