"""Model lifecycle hooks and soft deletes.

Runs on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set.
"""
import logging
import os

import pytest
import pytest_asyncio

from lunarphase import (
    BelongsTo,
    DateTimeField,
    ForeignKeyField,
    HasMany,
    IntegerField,
    Model,
    ModelBase,
    SoftDeletes,
    StringField,
    UnitOfWork,
    create_engine,
)
from lunarphase.migrations.diff import MigrationDiff
from lunarphase.migrations.schema import SchemaExtractor

ENGINES = [pytest.param("sqlite:///:memory:", id="sqlite")] + [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]

CALLS = []


class HkArticle(Model):
    __tablename__ = "hk_articles"
    title = StringField(nullable=False)
    slug = StringField()
    views = IntegerField(default=0)

    def before_save(self):
        CALLS.append("before_save")
        self.slug = self.title.lower().replace(" ", "-")  # written with the row

    async def after_save(self):  # hooks may be async
        CALLS.append("after_save")

    def before_create(self):
        CALLS.append("before_create")

    async def after_create(self):
        CALLS.append("after_create")
        if self.title == "fail after create":
            raise RuntimeError("after_create failed")

    def before_update(self):
        CALLS.append("before_update")

    def after_update(self):
        CALLS.append("after_update")

    def before_delete(self):
        CALLS.append("before_delete")
        if self.title == "keep me":
            raise PermissionError("cannot delete")

    def after_delete(self):
        CALLS.append("after_delete")
        if self.title == "fail after delete":
            raise RuntimeError("after_delete failed")


class HkNote(Model):  # only a before_* hook: no transaction needed
    __tablename__ = "hk_notes"
    body = StringField()

    def before_save(self):
        self.body = (self.body or "").strip()


class HkPlain(Model):
    __tablename__ = "hk_plain"
    body = StringField()


class HkAuthor(SoftDeletes):
    __tablename__ = "hk_authors"
    name = StringField(nullable=False)
    posts = HasMany(lambda: HkPost)


class HkPost(SoftDeletes):
    __tablename__ = "hk_posts"
    author_id = ForeignKeyField(HkAuthor, on_delete="CASCADE")
    title = StringField(nullable=False)
    author = BelongsTo(HkAuthor)

    def before_delete(self):
        CALLS.append(("before_delete", self.trashed))

    def after_delete(self):
        CALLS.append(("after_delete", self.trashed))

    def before_restore(self):
        CALLS.append("before_restore")

    async def after_restore(self):
        CALLS.append("after_restore")


MODELS = [HkArticle, HkNote, HkPlain, HkAuthor, HkPost]


@pytest_asyncio.fixture(params=ENGINES)
async def engine(request):
    engine = create_engine(request.param)
    for model in reversed(MODELS):
        await engine.execute(f"DROP TABLE IF EXISTS {model.__tablename__}")
    upgrade, _ = await MigrationDiff.generate_diff(MODELS)
    for sql in upgrade:
        await engine.execute(sql)
    CALLS.clear()
    yield engine
    for model in reversed(MODELS):
        await engine.execute(f"DROP TABLE IF EXISTS {model.__tablename__}")


def statements(caplog):
    return [r.getMessage().split("  ")[0] for r in caplog.records if r.name == "lunarphase.sql"]


# ---------------------------------------------------------------------------
# Hooks
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_hook_order_and_values_set_by_hooks(engine):
    article = await HkArticle.create(title="Hello World")
    assert CALLS == ["before_save", "before_create", "after_create", "after_save"]
    assert (await HkArticle.where(id=article.id).first()).slug == "hello-world"

    CALLS.clear()
    article.title = "Bye World"
    assert await article.save() is True
    assert CALLS == ["before_save", "before_update", "after_update", "after_save"]
    assert (await HkArticle.where(id=article.id).first()).slug == "bye-world"

    CALLS.clear()
    assert await article.save() is False  # nothing changed
    assert CALLS == ["before_save"]

    CALLS.clear()
    assert await article.delete() is True
    assert CALLS == ["before_delete", "after_delete"]
    assert await HkArticle.query().count() == 0


@pytest.mark.asyncio
async def test_raising_in_a_before_hook_stops_the_write(engine):
    article = await HkArticle.create(title="keep me")
    with pytest.raises(PermissionError):
        await article.delete()
    assert article._persisted
    assert await HkArticle.query().count() == 1


@pytest.mark.asyncio
async def test_raising_in_an_after_hook_rolls_the_write_back(engine):
    article = HkArticle(title="fail after create")
    with pytest.raises(RuntimeError, match="after_create failed"):
        await article.save()
    assert article.id is None and not article._persisted  # instance restored
    assert await HkArticle.query().count() == 0

    article = await HkArticle.create(title="fail after delete")
    with pytest.raises(RuntimeError, match="after_delete failed"):
        await article.delete()
    assert article._persisted
    assert await HkArticle.query().count() == 1

    # Inside a transaction the write is a savepoint; the outer work is kept.
    async with engine.transaction():
        await HkPlain.create(body="kept")
        with pytest.raises(RuntimeError):
            await HkArticle.create(title="fail after create")
    assert await HkPlain.query().count() == 1
    assert await HkArticle.query().count() == 1


@pytest.mark.asyncio
async def test_transactions_only_when_an_after_hook_can_fail(engine, caplog):
    caplog.set_level(logging.DEBUG, logger="lunarphase.sql")
    await HkPlain.create(body="x")
    note = await HkNote.create(body="  padded  ")
    assert note.body == "padded"
    assert "BEGIN" not in statements(caplog)
    await HkArticle.create(title="atomic")
    assert statements(caplog)[-1] == "COMMIT"


@pytest.mark.asyncio
async def test_hooks_in_a_unit_of_work_commit(engine, caplog):
    caplog.set_level(logging.DEBUG, logger="lunarphase.sql")
    async with UnitOfWork().begin() as uow:
        uow.register_new(HkArticle(title="One"))
        uow.register_new(HkArticle(title="Two"))
    assert CALLS.count("after_create") == 2
    assert not [s for s in statements(caplog) if "SAVEPOINT" in s]  # the commit's transaction suffices
    assert sorted(a.slug for a in await HkArticle.all()) == ["one", "two"]

    uow = UnitOfWork()
    good, bad = HkArticle(title="Three"), HkArticle(title="fail after create")
    uow.register_new(good)
    uow.register_new(bad)
    with pytest.raises(RuntimeError):
        await uow.commit()
    assert good.id is None and not good._persisted and bad.id is None
    assert await HkArticle.query().count() == 2


@pytest.mark.asyncio
async def test_bulk_operations_run_no_hooks(engine):
    await HkArticle.bulk_create([HkArticle(title="A b")])
    await HkArticle.where(title="A b").update(views=3)
    await HkArticle.where(title="A b").delete()
    assert CALLS == []


def test_hooks_are_detected_per_class():
    assert HkPlain._hooks == frozenset()
    assert HkNote._hooks == {"before_save"}
    assert len(HkArticle._hooks) == 8

    class HkChild(HkArticle):
        __tablename__ = "hk_children"

        def after_restore(self):
            pass

    assert HkChild._hooks == HkArticle._hooks | {"after_restore"}
    ModelBase.registry.remove(HkChild)


# ---------------------------------------------------------------------------
# Soft deletes
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_soft_delete_restore_and_force_delete(engine):
    author = await HkAuthor.create(name="Ada")
    keep = await HkPost.create(author_id=author.id, title="keep")
    gone = await HkPost.create(author_id=author.id, title="gone")

    assert await gone.delete() is True
    assert gone.trashed and gone._persisted
    assert CALLS == [("before_delete", False), ("after_delete", True)]
    assert [p.title for p in await HkPost.all()] == ["keep"]
    assert await HkPost.query().count() == 1
    assert await HkPost.where(title="gone").first() is None
    assert not await HkPost.where(title="gone").exists()
    assert sorted(p.title for p in await HkPost.with_trashed().all()) == ["gone", "keep"]
    assert [p.title for p in await HkPost.only_trashed().all()] == ["gone"]

    stored = await HkPost.with_trashed().where(id=gone.id).first()
    assert stored.deleted_at == gone.deleted_at and stored.deleted_at.microsecond == 0

    CALLS.clear()
    assert await gone.restore() is True
    assert CALLS == ["before_restore", "after_restore"]
    assert not gone.trashed and await HkPost.query().count() == 2
    assert await keep.restore() is False  # not deleted

    CALLS.clear()
    assert await gone.force_delete() is True
    assert CALLS == [("before_delete", False), ("after_delete", False)]
    assert await HkPost.with_trashed().count() == 1


@pytest.mark.asyncio
async def test_soft_delete_writes_only_deleted_at(engine):
    author = await HkAuthor.create(name="Ada")
    author.name = "Unsaved"
    await author.delete()
    assert author.get_dirty_changes() == {"name": "Unsaved"}  # still unsaved
    assert (await HkAuthor.with_trashed().where(id=author.id).first()).name == "Ada"


@pytest.mark.asyncio
async def test_query_level_soft_deletes(engine):
    author = await HkAuthor.create(name="Ada")
    for title in ("a", "b", "c", "d"):
        await HkPost.create(author_id=author.id, title=title)

    assert await HkPost.where(HkPost.title.in_(["a", "b"])).delete() == 2  # soft
    assert await HkPost.with_trashed().count() == 4
    assert await HkPost.query().update(title="x") == 2  # only rows not deleted
    # or_where() cannot reach deleted rows: the scope is ANDed with everything
    assert await HkPost.where(title="a").or_where(title="x").count() == 2
    assert await HkPost.where(HkPost.title == "a").count() == 0

    assert await HkPost.where(title="a").restore() == 1
    assert sorted(p.title for p in await HkPost.all()) == ["a", "x", "x"]
    assert await HkPost.where(title="x").force_delete() == 2
    assert await HkPost.only_trashed().force_delete() == 1
    assert [p.title for p in await HkPost.with_trashed().all()] == ["a"]


@pytest.mark.asyncio
async def test_relations_joins_and_subqueries_leave_deleted_rows_out(engine):
    ada = await HkAuthor.create(name="Ada")
    bob = await HkAuthor.create(name="Bob")
    await HkPost.create(author_id=ada.id, title="by ada")
    hidden = await HkPost.create(author_id=ada.id, title="hidden")
    bobs = await HkPost.create(author_id=bob.id, title="by bob")
    await hidden.delete()
    await bob.delete()

    assert [p.title for p in await ada.posts] == ["by ada"]
    assert await bobs.author is None  # the author is deleted
    loaded = await HkAuthor.with_relations("posts").with_trashed().order_by("name").all()
    assert [[p.title for p in await a.posts] for a in loaded] == [["by ada"], ["by bob"]]

    # Both tables have deleted_at: the scope names its table.
    joined = await HkPost.query().join(HkAuthor, HkPost.author_id == HkAuthor.id).order_by("hk_posts.title").all()
    assert [p.title for p in joined] == ["by ada", "by bob"]
    writers = await HkAuthor.with_trashed().where(HkAuthor.id.in_(HkPost.select("author_id"))).all()
    assert sorted(a.name for a in writers) == ["Ada", "Bob"]
    assert await HkAuthor.where(HkAuthor.id.in_(HkPost.only_trashed().select("author_id"))).count() == 1


@pytest.mark.asyncio
async def test_queries_over_a_cte_use_the_scope_of_the_cte_query(engine):
    author = await HkAuthor.create(name="Ada")
    await HkPost.create(author_id=author.id, title="live")
    await (await HkPost.create(author_id=author.id, title="deleted")).delete()
    titles = HkPost.select("id", "title").cte("hk_titles")  # no deleted_at column
    assert [p.title for p in await HkPost.query().from_cte(titles).all()] == ["live"]
    everything = HkPost.with_trashed().select("id", "title").cte("hk_all_titles")
    assert await HkPost.query().from_cte(everything).count() == 2


@pytest.mark.asyncio
async def test_unit_of_work_soft_deletes(engine):
    author = await HkAuthor.create(name="Ada")
    async with UnitOfWork().begin() as uow:
        loaded = await HkAuthor.where(id=author.id).first()
        uow.register_deleted(loaded)
    assert loaded.trashed
    assert await HkAuthor.query().count() == 0 and await HkAuthor.with_trashed().count() == 1


@pytest.mark.asyncio
async def test_soft_delete_column_is_created_last(engine):
    assert HkPost._field_names[-1] == "deleted_at"
    columns = (await SchemaExtractor.extract_from_db("hk_posts"))["columns"]
    assert "deleted_at" in columns


@pytest.mark.asyncio
async def test_soft_delete_definitions():
    with pytest.raises(TypeError, match="does not use soft deletes"):
        HkPlain.query().with_trashed()
    with pytest.raises(TypeError, match="does not use soft deletes"):
        await HkPlain.query().force_delete()
    with pytest.raises(TypeError, match="nullable DateTimeField"):
        class HkBad(SoftDeletes):
            __tablename__ = "hk_bad"
            deleted_at = DateTimeField(nullable=False)


def test_abstract_bases_get_no_automatic_primary_key():
    assert "id" not in SoftDeletes._fields

    class HkTag(SoftDeletes):  # declares its own key: no second one from the base
        __tablename__ = "hk_tags"
        code = StringField(primary_key=True)

    assert [n for n, f in HkTag._fields.items() if f.primary_key] == ["code"]

    class HkBase(Model):
        __tablename__ = "hk_base"
        name = StringField()

    class HkKeyed(HkBase):  # a concrete parent's automatic id is replaced too
        __tablename__ = "hk_keyed"
        code = StringField(primary_key=True)

    assert list(HkKeyed._fields) == ["name", "code"] and HkKeyed._primary_key_name == "code"
    for cls in (HkTag, HkBase, HkKeyed):
        ModelBase.registry.remove(cls)
