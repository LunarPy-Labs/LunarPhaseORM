"""The code of the cheat sheet (docs/en/syntax-cheatsheet.md).

tests/test_docs_examples.py runs this file, so every snippet on the page
works. The lines outside the `--8<--` sections create a throwaway database
and check that the snippets do what their comments say.
"""
import asyncio

from lunarphase import (
    BelongsTo,
    BelongsToMany,
    BooleanField,
    Count,
    DateTimeField,
    Factory,
    ForeignKeyField,
    HasMany,
    Index,
    IntegerField,
    JSONField,
    Model,
    SoftDeletes,
    StringField,
    Sum,
    UnitOfWork,
    create_engine,
    or_,
)
from lunarphase.migrations.diff import MigrationDiff


# --8<-- [start:models]
class Author(Model):                                   # table "authors", automatic id
    name = StringField(nullable=False)                 # VARCHAR(255) NOT NULL
    email = StringField(nullable=False, unique=True)
    posts = HasMany(lambda: Post)                      # relation, not a column


class Post(Model):
    title = StringField(nullable=False)
    views = IntegerField(nullable=False, default=0)
    published = BooleanField(default=False)
    data = JSONField(default={})                       # dict / list, stored as JSON
    created_at = DateTimeField()                       # naive UTC datetime
    author_id = ForeignKeyField(Author, on_delete="CASCADE", nullable=False)
    author = BelongsTo(Author)
    tags = BelongsToMany(lambda: Tag, through=lambda: PostTag)

    def before_save(self):                             # hook: runs before INSERT and UPDATE
        self.title = self.title.strip()


class Tag(Model):
    name = StringField(nullable=False, unique=True)


class PostTag(Model):                                  # link table of Post.tags
    __tablename__ = "post_tags"
    post_id = ForeignKeyField(Post, on_delete="CASCADE", nullable=False)
    tag_id = ForeignKeyField(Tag, on_delete="CASCADE", nullable=False)
    __indexes__ = [Index("post_id", "tag_id", unique=True)]


class Comment(SoftDeletes):                            # adds deleted_at; delete() keeps the row
    body = StringField()
    post_id = ForeignKeyField(Post, on_delete="CASCADE")
# --8<-- [end:models]


# --8<-- [start:factories]
class AuthorFactory(Factory[Author]):
    model = Author

    def definition(self, n):                           # n = 1, 2, 3, ...
        return {"name": f"Author {n}", "email": f"author{n}@example.com"}
# --8<-- [end:factories]


MODELS = [Author, Post, Tag, PostTag, Comment]


async def main():
    # --8<-- [start:connect]
    engine = create_engine("sqlite:///:memory:")       # becomes the default engine
    # create_engine("sqlite:///app.db")                # a file
    # create_engine("postgresql://user:password@localhost/app")   # pip install "lunarphase-orm[postgres]"
    # create_engine("mysql://user:password@localhost/app")        # pip install "lunarphase-orm[mysql]"
    # create_engine(url, echo=True, pool_size=20, replicas=[replica_url])
    # --8<-- [end:connect]

    for sql in (await MigrationDiff.generate_diff(MODELS))[0]:   # the tables (normally: lunarphase migrate)
        await engine.execute(sql)

    # --8<-- [start:create]
    ada = await Author.create(name="Ada", email="ada@example.com")   # INSERT; returns the object
    grace = Author(name="Grace", email="grace@example.com")          # only in memory, id is None
    await grace.save()                                               # INSERT; grace.id is set
    post = await Post.create(title="  Hello  ", author_id=ada.id)    # before_save strips the title
    await Post.bulk_create([{"title": f"Post {i}", "author_id": grace.id, "views": i * 10} for i in range(3)])
    authors = await AuthorFactory.create_many(2)                      # Author 1, Author 2
    # --8<-- [end:create]
    assert grace.id is not None and post.title == "Hello" and len(authors) == 2

    # --8<-- [start:read]
    everyone = await Author.all()                                    # List[Author]
    first = await Author.query().order_by("id").first()              # Optional[Author]
    ada = await Author.where(email="ada@example.com").first()        # None if nothing matches
    count = await Post.where(author_id=grace.id).count()             # int
    any_published = await Post.where(published=True).exists()       # bool
    items, total, pages = await Post.query().order_by("id").paginate(page=1, per_page=10)
    # --8<-- [end:read]
    assert len(everyone) == 4 and first.name == "Ada" and count == 3 and not any_published
    assert (len(items), total, pages) == (4, 4, 1)

    # --8<-- [start:filter]
    await Post.where(Post.views >= 10).all()                         # ==, !=, <, <=, >, >=
    await Post.where(Post.views.between(10, 100)).all()               # both ends included
    await Post.where(Post.id.in_([1, 2, 3])).all()                    # also .not_in([...])
    await Post.where(id__in=[1, 2, 3]).all()                          # the same, as a keyword
    await Post.where(Post.title.ilike("%hello%")).all()               # case-insensitive LIKE
    await Post.where(Post.created_at.is_null()).all()                 # or: Post.created_at == None
    await Post.where(Post.published == False, Post.views > 0).all()   # AND
    await Post.where(or_(Post.views > 15, Post.title == "Hello")).all()     # OR
    await Post.where((Post.views > 15) | (Post.title == "Hello")).all()     # OR, with operators
    await Post.where(~(Post.published == True)).all()                 # NOT
    await Post.where(Post.data["lang"] == "en").all()                 # a key inside a JSONField
    # --8<-- [end:filter]
    assert len(await Post.where((Post.views > 15) | (Post.title == "Hello")).all()) == 2

    # --8<-- [start:sort]
    await Post.query().order_by("title").all()                        # A to Z
    await Post.query().order_by("views", "desc").order_by("id").limit(10).offset(0).all()
    await Post.query().order_by("created_at", nulls="last").all()     # NULLs last on every database
    await Post.query().select("id", "title").all()                    # only these columns
    # --8<-- [end:sort]

    # --8<-- [start:aggregate]
    total_views = await Post.query().sum(Post.views)                  # also avg(), min(), max()
    per_author = await (
        Post.query()
        .select(Post.author_id, Count(), Sum(Post.views).as_("views"))
        .group_by(Post.author_id)
        .having(Count() > 1)
        .values()                                                     # list of dicts
    )
    # --8<-- [end:aggregate]
    assert total_views == 30 and per_author == [{"author_id": grace.id, "count": 3, "views": 30}]

    # --8<-- [start:update]
    post.title = "Hello, world"
    print(post.is_dirty, post.get_dirty_changes())                    # True {'title': 'Hello, world'}
    await post.save()                                                 # UPDATE of the changed columns only
    await Post.where(Post.id == post.id).update(views=Post.views + 1) # added up in the database
    await Post.where(author_id=grace.id).update(published=True)       # returns how many rows matched
    # --8<-- [end:update]
    assert (await Post.where(id=post.id).first()).views == 1

    # --8<-- [start:relations]
    author = await post.author                                        # BelongsTo: object or None
    posts = await grace.posts                                         # HasMany: list
    authors = await Author.with_relations("posts").all()              # load in advance
    authors = await Author.with_relations("posts.tags").all()         # and the posts' tags
    grace.clear_relation_cache("posts")                               # forget a loaded relation
    # --8<-- [end:relations]
    assert author.id == ada.id and len(posts) == 3

    # --8<-- [start:many_to_many]
    python = await Tag.create(name="python")
    sql = await Tag.create(name="sql")
    await post.tags.attach(python, sql)                               # add links
    await post.tags.detach(sql)                                       # remove one link
    await post.tags.sync([python])                                    # exactly these tags
    tags = await post.tags                                            # list of Tag
    # --8<-- [end:many_to_many]
    assert [tag.name for tag in tags] == ["python"]

    # --8<-- [start:transaction]
    async with engine.transaction():                                  # COMMIT at the end,
        await Tag.create(name="orm")                                  # ROLLBACK on an exception
        try:
            async with engine.transaction():                          # nested: a SAVEPOINT
                await Tag.create(name="orm")                          # duplicate: fails
        except Exception:
            pass                                                      # only the savepoint is undone
    # --8<-- [end:transaction]
    assert await Tag.where(name="orm").count() == 1

    # --8<-- [start:unit_of_work]
    async with UnitOfWork().begin() as uow:
        for draft in await Post.where(published=False).all():
            draft.views += 100                                        # no save(): tracked
        uow.register_new(Tag(name="async"))                           # INSERT at the end
        uow.register_deleted(sql)                                     # DELETE at the end
    # one transaction here, with batched UPDATEs
    # --8<-- [end:unit_of_work]
    assert await Tag.where(name="async").exists() and not await Tag.where(name="sql").exists()

    # --8<-- [start:soft_delete]
    comment = await Comment.create(body="Nice!", post_id=post.id)
    await comment.delete()                                            # sets deleted_at, keeps the row
    await Comment.all()                                               # leaves deleted rows out
    await Comment.with_trashed().all()                                # every row
    await comment.restore()                                           # deleted_at = NULL again
    await comment.force_delete()                                      # DELETE for real
    # --8<-- [end:soft_delete]
    assert await Comment.with_trashed().count() == 0

    # --8<-- [start:raw]
    rows = await engine.fetch_all("SELECT id, title FROM posts WHERE views > ?", (10,))   # dicts
    objects = await Post.raw("SELECT * FROM posts WHERE views > ?", [10])                # Post objects
    await engine.execute("UPDATE posts SET published = ? WHERE views = ?", (False, 0))
    # --8<-- [end:raw]
    assert len(rows) == len(objects) > 0

    # --8<-- [start:pydantic]
    PostOut = Post.to_pydantic()                     # responses: every field
    PostIn = Post.to_pydantic("create")              # request bodies: no id
    PostPatch = Post.to_pydantic("update")           # partial updates: every field optional
    body = PostIn.model_validate({"title": "From JSON", "author_id": ada.id})
    created = await Post.create(**body.model_dump())
    # --8<-- [end:pydantic]
    assert PostOut.model_validate(created).title == "From JSON" and "id" not in PostPatch.model_fields

    # --8<-- [start:delete]
    await created.delete()                                            # DELETE this row
    await Post.where(Post.views == 0).delete()                        # DELETE matching rows, returns the count
    # --8<-- [end:delete]
    assert not await Post.where(title="From JSON").exists()

    await engine.disconnect()


asyncio.run(main())
