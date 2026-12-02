from lunarphase import Seeder

from factories import AuthorFactory, PostFactory, TagFactory


class DatabaseSeeder(Seeder):
    async def run(self) -> None:
        tags = await TagFactory.create_many(3)
        for _ in range(3):
            author = await AuthorFactory.create()
            for post in await PostFactory.create_many(2, author_id=author.id):
                await post.tags.attach(*tags[:2])
