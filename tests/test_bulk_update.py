"""Batched UPDATEs: Model.bulk_update() and UnitOfWork.commit().

Runs on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set.
"""
import logging
import os
from datetime import datetime

import pytest
import pytest_asyncio

from lunarphase import (
    BooleanField,
    DateTimeField,
    FloatField,
    IntegerField,
    JSONField,
    Model,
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


class BuItem(Model):
    __tablename__ = "bu_items"
    name = StringField(nullable=False, unique=True)
    qty = IntegerField(default=0)
    price = FloatField()
    active = BooleanField()
    seen = DateTimeField()
    data = JSONField()


class BuTag(Model):
    __tablename__ = "bu_tags"
    code = StringField(primary_key=True)
    label = StringField()


class BuAudited(Model):
    __tablename__ = "bu_audited"
    name = StringField()
    calls = []

    def before_update(self):
        BuAudited.calls.append(("before_update", self.name))

    def after_save(self):
        BuAudited.calls.append(("after_save", self.name))


class BuCustomSave(Model):
    __tablename__ = "bu_custom"
    name = StringField()
    saved = []

    async def save(self, engine=None):
        BuCustomSave.saved.append(self.name)
        return await super().save(engine)


MODELS = [BuItem, BuTag, BuAudited, BuCustomSave]


@pytest_asyncio.fixture(params=ENGINES)
async def engine(request):
    engine = create_engine(request.param)
    for model in MODELS:
        await engine.execute(f"DROP TABLE IF EXISTS {model.__tablename__}")
    for sql in (await MigrationDiff.generate_diff(MODELS))[0]:
        await engine.execute(sql)
    BuAudited.calls.clear()
    BuCustomSave.saved.clear()
    yield engine
    for model in MODELS:
        await engine.execute(f"DROP TABLE IF EXISTS {model.__tablename__}")


@pytest.fixture
def updates(caplog):
    caplog.set_level(logging.DEBUG, logger="lunarphase.sql")

    def taken():
        found = [r.getMessage() for r in caplog.records if r.getMessage().startswith("UPDATE")]
        caplog.clear()
        return found

    return taken


async def make_items(count):
    await BuItem.bulk_create([{"name": f"item {i}", "qty": i} for i in range(count)])
    return await BuItem.query().order_by("id").all()  # MySQL's bulk_create cannot return ids


def statements_for(engine, rows):
    """UPDATE statements one batch of ``rows`` rows takes on this database."""
    return -(-rows // 200) if engine.dialect == "mysql" else 1


@pytest.mark.asyncio
async def test_bulk_update_writes_every_field_type(engine, updates):
    items = await make_items(3)
    moment = datetime(2026, 12, 2, 10, 30, 15)
    for item in items:
        item.qty += 10
        item.price = item.qty * 1.5
        item.active = item.qty % 2 == 0
        item.seen = moment
        item.data = {"id": item.id, "tags": ["a", "b"], "none": None}
    updates()
    assert await BuItem.bulk_update(items) == 3
    assert len(updates()) == statements_for(engine, 3)
    assert not any(item.is_dirty for item in items)  # snapshots refreshed

    stored = await BuItem.query().order_by("id").all()
    assert [(s.qty, s.price, s.active, s.seen, s.data) for s in stored] == [
        (i.qty, i.price, i.active, moment, {"id": i.id, "tags": ["a", "b"], "none": None}) for i in items
    ]
    items[0].price = None  # NULL values too
    assert await BuItem.bulk_update(items) == 1
    assert (await BuItem.where(id=items[0].id).first()).price is None


@pytest.mark.asyncio
async def test_rows_with_different_changes_keep_their_order(engine, updates):
    items = await make_items(5)
    items[0].qty = 100
    items[1].qty = 101
    items[2].name = "renamed"
    items[3].qty = 103  # its own run: the previous object changed another column
    items[4].qty = 104
    updates()
    assert await BuItem.bulk_update([*items, items[0]]) == 5
    statements = updates()
    assert ["qty" if "SET qty" in s else "name" for s in statements] == ["qty", "name", "qty"]  # runs of 2, 1, 2
    assert [(i.name, i.qty) for i in await BuItem.query().order_by("id").all()] == [
        ("item 0", 100), ("item 1", 101), ("renamed", 2), ("item 3", 103), ("item 4", 104)]
    assert await BuItem.bulk_update(items) == 0  # nothing changed: no SQL
    assert updates() == []
    items[0].qty = 1000
    assert await BuItem.bulk_update([items[0], items[0]]) == 1  # one instance, written once


@pytest.mark.asyncio
async def test_many_rows_on_mysql_use_several_case_statements(engine, updates):
    items = await make_items(450)
    for item in items:
        item.qty = -item.qty - 1
    updates()
    assert await BuItem.bulk_update(items) == 450
    assert len(updates()) == statements_for(engine, 450)
    assert await BuItem.query().sum(BuItem.qty) == -sum(range(1, 451))


@pytest.mark.asyncio
async def test_changed_primary_keys_are_written_alone(engine):
    tags = [await BuTag.create(code=f"t{i}", label="x") for i in range(3)]
    tags[0].code = "renamed"
    tags[1].label = "y"
    tags[2].label = "y"
    assert await BuTag.bulk_update(tags) == 3
    assert sorted((t.code, t.label) for t in await BuTag.all()) == [("renamed", "x"), ("t1", "y"), ("t2", "y")]

    # Same changed columns, key included: MySQL assigns SET items left to
    # right, so a batched CASE on the key would see the new key.
    for tag in tags[1:]:
        tag.code, tag.label = tag.code + "-new", "z"
    assert await BuTag.bulk_update(tags) == 2
    assert sorted((t.code, t.label) for t in await BuTag.all()) == [("renamed", "x"), ("t1-new", "z"), ("t2-new", "z")]


@pytest.mark.asyncio
async def test_failed_bulk_update_changes_nothing(engine):
    items = await make_items(3)
    items[0].qty = 50
    items[1].name = "item 2"  # already taken: unique violation
    with pytest.raises(Exception, match="(?i)unique|duplicate"):
        await BuItem.bulk_update(items)
    assert items[0].is_dirty and items[1].is_dirty  # still unsaved, as in the database
    assert [i.qty for i in await BuItem.query().order_by("id").all()] == [0, 1, 2]


@pytest.mark.asyncio
async def test_bulk_update_errors(engine):
    with pytest.raises(ValueError, match="not stored yet"):
        await BuItem.bulk_update([BuItem(name="new")])
    with pytest.raises(TypeError, match=r"BuItem.bulk_update\(\) got"):
        await BuItem.bulk_update([BuTag(code="x")])
    assert await BuItem.bulk_update([]) == 0


@pytest.mark.asyncio
async def test_unit_of_work_commit_batches_updates(engine, updates):
    await make_items(30)
    async with UnitOfWork().begin():
        items = await BuItem.query().order_by("id").all()
        for item in items:
            item.qty += 1
        updates()
    assert len(updates()) == statements_for(engine, 30)
    assert [i.qty for i in await BuItem.query().order_by("id").all()] == list(range(1, 31))


@pytest.mark.asyncio
async def test_unit_of_work_keeps_hooks_and_custom_save(engine, updates):
    audited = [await BuAudited.create(name=f"a{i}") for i in range(2)]
    custom = [await BuCustomSave.create(name=f"c{i}") for i in range(2)]
    BuAudited.calls.clear()
    BuCustomSave.saved.clear()
    async with UnitOfWork().begin() as uow:
        for obj in [*audited, *custom]:
            uow.register_dirty(obj)
            obj.name += "!"
        updates()
    assert len(updates()) == 4  # one by one
    assert BuAudited.calls == [("before_update", "a0!"), ("after_save", "a0!"),
                               ("before_update", "a1!"), ("after_save", "a1!")]
    assert BuCustomSave.saved == ["c0!", "c1!"]

    for obj in audited:
        obj.name += "?"
    BuAudited.calls.clear()
    assert await BuAudited.bulk_update(audited) == 2  # bulk_update runs no hooks
    assert BuAudited.calls == []


@pytest.mark.asyncio
async def test_failed_unit_of_work_commit_restores_batched_rows(engine):
    items = await make_items(3)
    uow = UnitOfWork()
    for item in items:
        uow.register_dirty(item)
    items[0].qty = 7
    items[1].qty = 8
    items[2].name = "item 0"  # unique violation after the batch of two was written
    with pytest.raises(Exception, match="(?i)unique|duplicate"):
        await uow.commit()
    assert items[0].is_dirty and items[1].is_dirty
    assert [i.qty for i in await BuItem.query().order_by("id").all()] == [0, 1, 2]


@pytest.mark.asyncio
async def test_execute_many(engine):
    await engine.execute_many("INSERT INTO bu_tags (code, label) VALUES (?, ?)", [("a", "1"), ("b", "2")])
    await engine.execute_many("UPDATE bu_tags SET label = ? WHERE code = ?", [("x", "a"), ("y", "b")])
    await engine.execute_many("UPDATE bu_tags SET label = ? WHERE code = ?", [])
    assert sorted((t.code, t.label) for t in await BuTag.all()) == [("a", "x"), ("b", "y")]
