from lunarphase import Factory

from models import Author, Post, Tag


class AuthorFactory(Factory[Author]):
    model = Author

    def definition(self, n):
        return {"name": f"Author {n}", "email": f"author{n}@example.com"}


class PostFactory(Factory[Post]):
    model = Post

    def definition(self, n):
        return {"title": f"Post {n}", "published": True, "author_id": AuthorFactory}


class TagFactory(Factory[Tag]):
    model = Tag

    def definition(self, n):
        return {"name": f"tag-{n}"}
