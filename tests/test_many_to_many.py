"""BelongsToMany (pivot tables) and nested eager loading.

Runs on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set.
"""
import asyncio
import logging
import os

import pytest
import pytest_asyncio

from lunarphase import (
    BelongsTo,
    BelongsToMany,
    ForeignKeyField,
    HasMany,
    Index,
    Model,
    SoftDeletes,
    StringField,
    UnitOfWork,
    create_engine,
)
from lunarphase.migrations.diff import MigrationDiff

ENGINES = [pytest.param("sqlite:///:memory:", id="sqlite")] + [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]


class MmAuthor(Model):
    __tablename__ = "mm_authors"
    name = StringField(nullable=False)
    posts = HasMany(lambda: MmPost)


class MmPost(Model):
    __tablename__ = "mm_posts"
    author_id = ForeignKeyField(MmAuthor, on_delete="CASCADE")
    title = StringField(nullable=False)
    author = BelongsTo(MmAuthor)
    comments = HasMany(lambda: MmComment)
    tags = BelongsToMany(lambda: MmTag, through=lambda: MmPostTag)


class MmTag(SoftDeletes):
    __tablename__ = "mm_tags"
    name = StringField(nullable=False)
    posts = BelongsToMany(MmPost, through=lambda: MmPostTag)


class MmPostTag(Model):  # the pivot: one row per link
    __tablename__ = "mm_post_tags"
    post_id = ForeignKeyField(MmPost, on_delete="CASCADE", nullable=False)
    tag_id = ForeignKeyField(MmTag, on_delete="CASCADE", nullable=False)
    added_by = StringField(default="system")
    __indexes__ = [Index("post_id", "tag_id", unique=True)]


class MmComment(Model):
    __tablename__ = "mm_comments"
    post_id = ForeignKeyField(MmPost, on_delete="CASCADE")
    author_id = ForeignKeyField(MmAuthor, on_delete="CASCADE")
    body = StringField()
    author = BelongsTo(MmAuthor)
    post = BelongsTo(MmPost)


class MmUser(Model):  # related to itself through a table without a model
    __tablename__ = "mm_users"
    name = StringField(nullable=False)
    friends = BelongsToMany(lambda: MmUser, through="mm_friendships", foreign_key="user_id", related_key="friend_id")


MODELS = [MmAuthor, MmPost, MmTag, MmPostTag, MmComment, MmUser]
TABLES = ["mm_friendships", "mm_comments", "mm_post_tags", "mm_tags", "mm_posts", "mm_authors", "mm_users"]


@pytest_asyncio.fixture(params=ENGINES)
async def engine(request):
    engine = create_engine(request.param)
    for table in TABLES:
        await engine.execute(f"DROP TABLE IF EXISTS {table}")
    upgrade, _ = await MigrationDiff.generate_diff(MODELS)
    for sql in upgrade:
        await engine.execute(sql)
    await engine.execute("CREATE TABLE mm_friendships (user_id INTEGER NOT NULL, friend_id INTEGER NOT NULL, "
                         "since VARCHAR(20))")
    yield engine
    for table in TABLES:
        await engine.execute(f"DROP TABLE IF EXISTS {table}")


@pytest.fixture
def selects(caplog):
    caplog.set_level(logging.DEBUG, logger="lunarphase.sql")

    def taken():
        found = [r.getMessage() for r in caplog.records if r.getMessage().startswith("SELECT")]
        caplog.clear()
        return found

    return taken


async def names(awaitable):
    return sorted(obj.name for obj in await awaitable)


@pytest_asyncio.fixture
async def blog(engine):
    ada = await MmAuthor.create(name="Ada")
    bob = await MmAuthor.create(name="Bob")
    first = await MmPost.create(author_id=ada.id, title="first")
    second = await MmPost.create(author_id=ada.id, title="second")
    third = await MmPost.create(author_id=bob.id, title="third")
    python, sql, rust = [await MmTag.create(name=n) for n in ("python", "sql", "rust")]
    await first.tags.attach(python, sql)
    await second.tags.attach(python)
    await MmComment.create(post_id=first.id, author_id=bob.id, body="nice")
    await MmComment.create(post_id=first.id, author_id=ada.id, body="thanks")
    await MmComment.create(post_id=third.id, author_id=ada.id, body="hm")
    return {"ada": ada, "bob": bob, "posts": [first, second, third], "tags": [python, sql, rust]}


@pytest.mark.asyncio
async def test_attach_detach_and_sync(engine, blog):
    first, second, third = blog["posts"]
    python, sql, rust = blog["tags"]
    assert await names(first.tags) == ["python", "sql"]
    assert sorted(p.title for p in await python.posts) == ["first", "second"]
    assert await third.tags == []

    assert await first.tags.attach(sql, rust.id) == 1  # sql is already linked; keys work too
    assert await names(first.tags) == ["python", "rust", "sql"]
    pivot = {(r.post_id, r.tag_id): r.added_by for r in await MmPostTag.all()}
    assert pivot[(first.id, rust.id)] == "system"  # the pivot model's default

    assert await first.tags.detach(rust) == 1
    assert await names(first.tags) == ["python", "sql"]
    assert await first.tags.sync([sql, rust], added_by="sync") == {"attached": [rust.id], "detached": [python.id]}
    assert await names(first.tags) == ["rust", "sql"]
    assert (await MmPostTag.where(post_id=first.id, tag_id=rust.id).first()).added_by == "sync"
    assert await first.tags.sync([sql, rust]) == {"attached": [], "detached": []}

    assert await first.tags.detach() == 2
    assert await first.tags == []
    assert await names(second.tags) == ["python"]  # other posts untouched


@pytest.mark.asyncio
async def test_loading_in_a_loop_is_one_query(engine, blog, selects):
    posts = await MmPost.query().order_by("id").all()
    selects()
    tags = [sorted(t.name for t in await post.tags) for post in posts]
    assert tags == [["python", "sql"], ["python"], []]
    assert len(selects()) == 1  # sibling loading through the pivot

    python_of_first = next(t for t in await posts[0].tags if t.name == "python")
    python_of_second = (await posts[1].tags)[0]
    assert python_of_first is python_of_second  # one instance per tag row

    # The tags loaded through the pivot are siblings in turn.
    selects()
    assert sorted([len(await tag.posts) for tag in await posts[0].tags]) == [1, 2]
    assert len(selects()) == 1

    # Changing the links clears the cached relation.
    await posts[2].tags.attach(*(await posts[0].tags))
    assert len(await posts[2].tags) == 2

    singles = [await MmPost.where(id=p.id).first() for p in posts]
    selects()
    results = await asyncio.gather(*(p.tags for p in singles))
    assert [len(r) for r in results] == [2, 1, 2]
    assert len(selects()) == 1  # concurrent accesses are coalesced


@pytest.mark.asyncio
async def test_soft_deleted_targets_are_left_out(engine, blog):
    first = blog["posts"][0]
    await blog["tags"][1].delete()  # sql
    assert await names(first.tags) == ["python"]
    posts = await MmPost.with_relations("tags").order_by("id").all()
    assert [len(await p.tags) for p in posts] == [1, 1, 0]


@pytest.mark.asyncio
async def test_nested_eager_loading(engine, blog, selects):
    authors = await MmAuthor.with_relations("posts.comments.author", "posts.tags").order_by("name").all()
    assert len(selects()) == 5  # authors, posts, comments, comment authors, tags
    ada, bob = authors
    first, second = sorted(await ada.posts, key=lambda p: p.id)
    assert sorted(c.body for c in await first.comments) == ["nice", "thanks"]
    assert sorted([(await c.author).name for c in await first.comments]) == ["Ada", "Bob"]
    assert await names(first.tags) == ["python", "sql"]
    assert await second.comments == []
    assert [(await c.author).name for c in await (await bob.posts)[0].comments] == ["Ada"]
    assert selects() == []  # everything came from memory

    # A comment without an author: the chain stops there for that comment.
    await MmComment.create(post_id=first.id, body="anonymous")
    comments = await MmComment.with_relations("post", "author.posts").order_by("id").all()
    assert [c.body for c in comments if await c.author is None] == ["anonymous"]
    assert sorted([len(await (await c.author).posts) for c in comments if await c.author]) == [1, 2, 2]

    with pytest.raises(ValueError, match=r"MmPost has no relation named 'nope' \(in 'posts.nope'\)"):
        MmAuthor.with_relations("posts.nope")
    with pytest.raises(ValueError, match="no relation named 'title'"):
        MmPost.with_relations("title")


@pytest.mark.asyncio
async def test_self_referential_relation_through_a_plain_table(engine):
    ada, bob, cy = [await MmUser.create(name=n) for n in ("Ada", "Bob", "Cy")]
    assert await ada.friends.attach(bob, cy, since="2026") == 2
    assert await names(ada.friends) == ["Bob", "Cy"]
    assert await bob.friends == []  # links are one-way
    rows = await engine.fetch_all("SELECT since FROM mm_friendships")
    assert [r["since"] for r in rows] == ["2026", "2026"]
    loaded = await MmUser.with_relations("friends.friends").order_by("id").all()
    assert [len(await u.friends) for u in loaded] == [2, 0, 0]


@pytest.mark.asyncio
async def test_identity_map_and_transactions(engine, blog):
    first = blog["posts"][0]
    async with UnitOfWork().begin():
        post = await MmPost.where(id=first.id).first()
        python = await MmTag.where(name="python").first()
        assert python in await post.tags  # the session's instance

    with pytest.raises(RuntimeError):
        async with engine.transaction():
            await first.tags.attach(blog["tags"][2])
            raise RuntimeError("roll back")
    assert await names(first.tags) == ["python", "sql"]


@pytest.mark.asyncio
async def test_errors(engine, blog):
    with pytest.raises(ValueError, match="save the MmPost"):
        await MmPost(title="draft").tags.attach(blog["tags"][0])
    with pytest.raises(ValueError, match="save the MmTag"):
        await blog["posts"][0].tags.attach(MmTag(name="new"))

    class MmFollow(Model):
        __tablename__ = "mm_follows"
        follower_id = ForeignKeyField(MmUser)
        followed_id = ForeignKeyField(MmUser)

    class MmBadUser(Model):
        __tablename__ = "mm_bad_users"
        follows = BelongsToMany(MmUser, through=MmFollow)

    with pytest.raises(ValueError, match="several foreign keys to MmUser"):
        MmBadUser.follows.pivot_keys()

    class MmSelf(Model):
        __tablename__ = "mm_self"
        peers = BelongsToMany(lambda: MmSelf, through="mm_peers")  # both columns would be mmself_id

    with pytest.raises(ValueError, match="pass foreign_key= and related_key="):
        MmSelf.peers.pivot_keys()

    class MmBadThrough(Model):
        __tablename__ = "mm_bad_through"
        links = BelongsToMany(MmUser, through="bad table")

    with pytest.raises(TypeError, match="through= must be a model or a table name"):
        MmBadThrough.links.pivot_table
    for cls in (MmFollow, MmBadUser, MmSelf, MmBadThrough):
        type(Model).registry.remove(cls)
