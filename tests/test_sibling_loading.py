"""Sibling loading: relation access on instances returned by the same query is
loaded for all of them at once, so sequential loops do not cause N+1 queries."""
import asyncio
import gc

import pytest
import pytest_asyncio

from lunarphase import BelongsTo, HasMany, HasOne, IntegerField, Model, StringField, UnitOfWork, create_engine


class SlAuthor(Model):
    __tablename__ = "sl_authors"
    name = StringField()
    posts = HasMany(lambda: SlPost, foreign_key="author_id")
    profile = HasOne(lambda: SlProfile, foreign_key="author_id")


class SlPost(Model):
    __tablename__ = "sl_posts"
    title = StringField()
    author_id = IntegerField()
    author = BelongsTo(SlAuthor, foreign_key="author_id")
    comments = HasMany(lambda: SlComment, foreign_key="post_id")


class SlComment(Model):
    __tablename__ = "sl_comments"
    body = StringField()
    post_id = IntegerField()


class SlProfile(Model):
    __tablename__ = "sl_profiles"
    bio = StringField()
    author_id = IntegerField()


SCHEMA = [
    "CREATE TABLE sl_authors (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT)",
    "CREATE TABLE sl_posts (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, author_id INTEGER)",
    "CREATE TABLE sl_comments (id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT, post_id INTEGER)",
    "CREATE TABLE sl_profiles (id INTEGER PRIMARY KEY AUTOINCREMENT, bio TEXT, author_id INTEGER)",
]


class Queries:
    """Records every SELECT (and its parameters) issued through engine.fetch_all / fetch_rows."""

    def __init__(self, engine):
        self.log = []
        for method in ("fetch_all", "fetch_rows"):
            original = getattr(engine, method)

            async def recording(sql, params=(), _original=original):
                self.log.append((sql, params))
                return await _original(sql, params)

            setattr(engine, method, recording)

    @property
    def count(self):
        return len(self.log)


@pytest_asyncio.fixture
async def engine():
    eng = create_engine("sqlite:///:memory:")
    for ddl in SCHEMA:
        await eng.execute(ddl)
    for i in range(3):
        author = await SlAuthor.create(name=f"A{i}")
        await SlProfile.create(bio=f"bio {i}", author_id=author.id)
        for j in range(2):
            post = await SlPost.create(title=f"P{i}.{j}", author_id=author.id)
            for k in range(2):
                await SlComment.create(body=f"C{i}.{j}.{k}", post_id=post.id)
    return eng


@pytest.mark.asyncio
async def test_sequential_loop_runs_one_query_per_relation(engine):
    authors = await SlAuthor.all()
    queries = Queries(engine)
    for author in authors:
        posts = await author.posts
        profile = await author.profile
        assert [p.author_id for p in posts] == [author.id, author.id]
        assert profile.bio == f"bio {author.id - 1}"
    assert queries.count == 2  # one for posts, one for profiles


@pytest.mark.asyncio
async def test_nested_relations_batch_per_level(engine):
    authors = await SlAuthor.all()
    queries = Queries(engine)
    bodies = []
    for author in authors:
        for post in await author.posts:
            bodies.extend(c.body for c in await post.comments)
    assert len(bodies) == 12
    assert queries.count == 2  # posts for all authors, comments for all posts


@pytest.mark.asyncio
async def test_belongs_to_in_a_loop(engine):
    posts = await SlPost.all()
    queries = Queries(engine)
    names = [(await post.author).name for post in posts]
    assert names == ["A0", "A0", "A1", "A1", "A2", "A2"]
    assert queries.count == 1


@pytest.mark.asyncio
async def test_concurrent_access_on_siblings_shares_one_load(engine):
    authors = await SlAuthor.all()
    queries = Queries(engine)
    results = await asyncio.gather(*(a.posts for a in authors))
    assert [len(r) for r in results] == [2, 2, 2]
    assert queries.count == 1


@pytest.mark.asyncio
async def test_single_instance_is_not_cached(engine):
    author = await SlAuthor.where(name="A0").first()
    queries = Queries(engine)
    assert len(await author.posts) == 2
    await SlPost.create(title="new", author_id=author.id)
    assert len(await author.posts) == 3  # fresh query, no stale cache
    assert queries.count == 2


@pytest.mark.asyncio
async def test_sibling_results_are_cached_until_cleared(engine):
    authors = await SlAuthor.all()
    first = authors[0]
    assert len(await first.posts) == 2
    await SlPost.create(title="new", author_id=first.id)

    queries = Queries(engine)
    assert len(await first.posts) == 2  # cached
    assert queries.count == 0
    first.clear_relation_cache("posts")
    assert len(await first.posts) == 3
    assert queries.count == 1


@pytest.mark.asyncio
async def test_sibling_loading_can_be_turned_off(engine):
    authors = await SlAuthor.query().sibling_loading(False).all()
    queries = Queries(engine)
    for author in authors:
        await author.posts
    assert queries.count == 3

    queries.log.clear()
    await asyncio.gather(*(a.posts for a in authors))  # concurrent access is still batched
    assert queries.count == 1


@pytest.mark.asyncio
async def test_siblings_are_held_weakly(engine):
    authors = await SlAuthor.all()
    kept = authors[0]
    del authors
    gc.collect()
    queries = Queries(engine)
    await kept.posts
    (sql, params), = queries.log
    assert params == (kept.id,)  # only the instance still alive is loaded


@pytest.mark.asyncio
async def test_changed_foreign_key_is_reloaded(engine):
    posts = await SlPost.all()
    first = posts[0]
    assert (await first.author).name == "A0"
    first.author_id = 3
    assert (await first.author).name == "A2"


@pytest.mark.asyncio
async def test_failed_sibling_load_raises_then_retries(engine, monkeypatch):
    authors = await SlAuthor.all()
    descriptor = SlAuthor.__dict__["posts"]

    async def broken(instances):
        raise RuntimeError("database went away")

    monkeypatch.setattr(descriptor, "eager_load", broken)
    with pytest.raises(RuntimeError):
        await authors[0].posts
    monkeypatch.undo()
    assert len(await authors[1].posts) == 2


@pytest.mark.asyncio
async def test_sibling_loading_inside_transaction_and_session(engine):
    async with engine.transaction():
        authors = await SlAuthor.all()
        queries = Queries(engine)
        for author in authors:
            await author.posts
        assert queries.count == 1

    uow = UnitOfWork()
    async with uow.begin():
        authors = await SlAuthor.all()
        for author in authors:
            for post in await author.posts:
                assert (await post.author) is author  # identity map + cached siblings


@pytest.mark.asyncio
async def test_raw_results_are_siblings(engine):
    authors = await SlAuthor.raw("SELECT * FROM sl_authors ORDER BY id")
    queries = Queries(engine)
    for author in authors:
        await author.posts
    assert queries.count == 1
