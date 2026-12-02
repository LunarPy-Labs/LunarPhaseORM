"""Nested engine.transaction() blocks are savepoints.

Runs on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set.
"""
import asyncio
import logging
import os

import pytest
import pytest_asyncio

from lunarphase import IntegerField, Model, StringField, UnitOfWork, create_engine
from lunarphase.migrations.diff import MigrationDiff

ENGINES = [pytest.param("sqlite:///:memory:", id="sqlite")] + [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]


class SpItem(Model):
    __tablename__ = "sp_items"
    code = StringField(nullable=False, unique=True)
    qty = IntegerField(default=0)


@pytest_asyncio.fixture(params=ENGINES)
async def engine(request):
    engine = create_engine(request.param)
    await engine.execute("DROP TABLE IF EXISTS sp_items")
    upgrade, _ = await MigrationDiff.generate_diff([SpItem])
    for sql in upgrade:
        await engine.execute(sql)
    yield engine
    await engine.execute("DROP TABLE IF EXISTS sp_items")


async def codes():
    return sorted(item.code for item in await SpItem.all())


class Boom(Exception):
    pass


@pytest.mark.asyncio
async def test_failed_nested_block_rolls_back_only_itself(engine):
    async with engine.transaction():
        await SpItem.create(code="outer-1")
        with pytest.raises(Boom):
            async with engine.transaction():
                await SpItem.create(code="inner")
                raise Boom
        assert await codes() == ["outer-1"]
        await SpItem.create(code="outer-2")
    assert await codes() == ["outer-1", "outer-2"]


@pytest.mark.asyncio
async def test_nested_blocks_commit_with_the_outer_one(engine):
    with pytest.raises(Boom):
        async with engine.transaction():
            async with engine.transaction():
                await SpItem.create(code="a")
                async with engine.transaction():
                    await SpItem.create(code="b")
            raise Boom  # the outer failure undoes the released savepoints too
    assert await codes() == []

    async with engine.transaction():
        async with engine.transaction():
            await SpItem.create(code="a")
            with pytest.raises(Boom):
                async with engine.transaction():
                    await SpItem.create(code="b")
                    raise Boom
            await SpItem.create(code="c")
    assert await codes() == ["a", "c"]


@pytest.mark.asyncio
async def test_database_error_inside_a_savepoint_can_be_recovered(engine):
    # PostgreSQL refuses every statement after an error until the transaction
    # (or the savepoint) is rolled back; the other databases behave the same here.
    async with engine.transaction():
        await SpItem.create(code="taken")
        with pytest.raises(Exception, match="(?i)unique|duplicate"):
            async with engine.transaction():
                await SpItem.create(code="taken")
        await SpItem.create(code="free")
    assert await codes() == ["free", "taken"]


@pytest.mark.asyncio
async def test_savepoint_false_joins_the_outer_transaction(engine):
    async with engine.transaction():
        with pytest.raises(Boom):
            async with engine.transaction(savepoint=False):
                await SpItem.create(code="kept")
                raise Boom
    assert await codes() == ["kept"]


@pytest.mark.asyncio
async def test_failed_bulk_create_inside_a_transaction_leaves_no_rows(engine):
    async with engine.transaction():
        await SpItem.create(code="x")
        with pytest.raises(Exception, match="(?i)unique|duplicate"):
            await SpItem.bulk_create([{"code": "y"}, {"code": "z"}, {"code": "x"}], batch_size=1)
    assert await codes() == ["x"]


@pytest.mark.asyncio
async def test_failed_unit_of_work_commit_inside_a_transaction(engine):
    async with engine.transaction():
        await SpItem.create(code="x")
        uow = UnitOfWork()
        first, duplicate = SpItem(code="new"), SpItem(code="x")
        uow.register_new(first)
        uow.register_new(duplicate)
        with pytest.raises(Exception, match="(?i)unique|duplicate"):
            await uow.commit()
        assert first.id is None and not first._persisted  # in-memory state restored ...
        assert await codes() == ["x"]  # ... and so is the database
    assert await codes() == ["x"]


@pytest.mark.asyncio
async def test_cancelled_nested_block_rolls_back(engine):
    started = asyncio.Event()

    async def nested():
        async with engine.transaction():
            await SpItem.create(code="cancelled")
            started.set()
            await asyncio.sleep(10)

    async with engine.transaction():
        task = asyncio.create_task(nested())
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await SpItem.create(code="after")
    assert await codes() == ["after"]


@pytest.mark.asyncio
async def test_savepoint_statements_are_logged(engine, caplog):
    caplog.set_level(logging.DEBUG, logger="lunarphase.sql")
    async with engine.transaction():
        with pytest.raises(Boom):
            async with engine.transaction():
                raise Boom
        async with engine.transaction():
            pass
    statements = [r.getMessage() for r in caplog.records if "SAVEPOINT" in r.getMessage()]
    assert statements == [
        "SAVEPOINT lunarphase_sp_1", "ROLLBACK TO SAVEPOINT lunarphase_sp_1", "RELEASE SAVEPOINT lunarphase_sp_1",
        "SAVEPOINT lunarphase_sp_2", "RELEASE SAVEPOINT lunarphase_sp_2",
    ]


# Tasks sharing one transaction run their statements on one connection, which
# only aiosqlite allows concurrently.

@pytest.mark.asyncio
async def test_concurrent_nested_blocks_that_succeed(engine):
    if engine.dialect != "sqlite":
        pytest.skip("concurrent statements on one connection")

    async def add(code):
        async with engine.transaction():
            await SpItem.create(code=code)
            await asyncio.sleep(0)
            await SpItem.create(code=code + "2")

    async with engine.transaction():
        await asyncio.gather(add("a"), add("b"), add("c"))
    assert await codes() == ["a", "a2", "b", "b2", "c", "c2"]


@pytest.mark.asyncio
async def test_failure_after_another_task_wrote_inside_the_block_rolls_back_everything(engine):
    if engine.dialect != "sqlite":
        pytest.skip("concurrent statements on one connection")
    opened, written = asyncio.Event(), asyncio.Event()

    async def nested():
        async with engine.transaction():
            opened.set()
            await written.wait()
            raise Boom  # rolling back to the savepoint would also undo "other"

    async def other():
        await opened.wait()
        await SpItem.create(code="other")
        written.set()

    with pytest.raises(RuntimeError, match="another task wrote inside it"):
        async with engine.transaction():
            results = await asyncio.gather(nested(), other(), return_exceptions=True)
            assert isinstance(results[0], Boom)
    assert await codes() == []


@pytest.mark.asyncio
async def test_failure_while_another_tasks_savepoint_is_open_rolls_back_everything(engine):
    if engine.dialect != "sqlite":
        pytest.skip("concurrent statements on one connection")
    first_open, second_open, first_done = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def first():
        async with engine.transaction():
            first_open.set()
            await second_open.wait()
            raise Boom

    async def second():
        await first_open.wait()
        async with engine.transaction():
            await SpItem.create(code="second")
            second_open.set()
            await first_done.wait()

    async def run_first():
        try:
            await first()
        finally:
            first_done.set()

    with pytest.raises(RuntimeError, match="another task's nested transaction was open"):
        async with engine.transaction():
            results = await asyncio.gather(run_first(), second(), return_exceptions=True)
            assert isinstance(results[0], Boom) and results[1] is None
    assert await codes() == []


@pytest.mark.asyncio
async def test_write_inside_a_released_inner_block_counts_for_the_enclosing_one(engine):
    if engine.dialect != "sqlite":
        pytest.skip("concurrent statements on one connection")
    opened, written = asyncio.Event(), asyncio.Event()

    async def nested():
        async with engine.transaction():
            async with engine.transaction():
                opened.set()
                await written.wait()
            raise Boom  # the outer savepoint now covers the other task's write

    async def other():
        await opened.wait()
        await SpItem.create(code="other")
        written.set()

    with pytest.raises(RuntimeError, match="another task wrote inside it"):
        async with engine.transaction():
            await asyncio.gather(nested(), other(), return_exceptions=True)
    assert await codes() == []
