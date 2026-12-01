"""Migrations detect changed columns (type, nullability, default).

PostgreSQL: ALTER COLUMN; MySQL: MODIFY COLUMN; SQLite: a table rebuild run
with foreign keys off. Runs on SQLite, plus MySQL / PostgreSQL when
LUNARPHASE_TEST_*_URL is set.
"""
import os
import warnings

import pytest
import pytest_asyncio

from lunarphase import (
    BooleanField,
    DateTimeField,
    FloatField,
    ForeignKeyField,
    IntegerField,
    JSONField,
    Model,
    StringField,
    create_engine,
    get_engine,
)
from lunarphase.migrations.columns import EXPRESSION, canonical_type, extract_columns
from lunarphase.migrations.diff import MigrationDiff, MigrationWarning
from lunarphase.migrations.runner import MIGRATIONS_TABLE, MigrationRunner
from lunarphase.migrations.schema import SchemaExtractor

ENGINES = [pytest.param("sqlite:///:memory:", id="sqlite")] + [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]
TABLES = ["cc_children", "cc_codes", "cc_events", "cc_items", "cc_parents", "cc_all"]  # children first


class CcItemV1(Model):
    __tablename__ = "cc_items"
    name = StringField()
    qty = IntegerField(default=0)
    price = FloatField()
    active = BooleanField(default=False)
    note = StringField(default="it's")


class CcItemV2(Model):
    __tablename__ = "cc_items"
    name = StringField(nullable=False)  # nullability
    qty = IntegerField(default=5)  # default
    price = IntegerField()  # type: float -> integer
    active = BooleanField(default=True)  # boolean default
    note = StringField()  # default removed


@pytest_asyncio.fixture(params=ENGINES)
async def engine(request):
    engine = create_engine(request.param)
    await drop_tables(engine)
    yield engine
    await drop_tables(engine)


async def drop_tables(engine):
    if engine.dialect == "sqlite":
        await engine.execute("DROP VIEW IF EXISTS cc_view")
    for table in (*TABLES, MIGRATIONS_TABLE):
        await engine.execute(f"DROP TABLE IF EXISTS {table}")


async def migrate(models):
    upgrade, downgrade = await MigrationDiff.generate_diff(models)
    await run(upgrade)
    return upgrade, downgrade


async def run(statements):
    for sql in statements:
        await get_engine().execute(sql)


async def columns(table):
    return await extract_columns(table)


@pytest.mark.asyncio
async def test_type_nullability_and_default_changes(engine):
    dialect = engine.dialect
    await migrate([CcItemV1])
    await CcItemV1.create(name="bolt", qty=3, price=2.0, active=True)
    await CcItemV1.create(name="nut", price=4.0)

    upgrade, downgrade = await migrate([CcItemV2])
    assert upgrade
    cols = await columns("cc_items")
    assert cols["name"].nullable is False
    assert cols["qty"].default == 5 and cols["note"].default is None
    assert cols["active"].default in (True, 1)
    assert canonical_type(cols["price"].type, dialect) == canonical_type("INTEGER", dialect)
    assert await MigrationDiff.generate_diff([CcItemV2]) == ([], [])  # nothing left: no false changes

    rows = sorted((i.name, i.qty, i.price, i.active, i.note) for i in await CcItemV2.all())
    assert rows == [("bolt", 3, 2, True, "it's"), ("nut", 0, 4, False, "it's")]  # data kept
    with pytest.raises(Exception, match="(?i)not.null|null value|cannot be null"):
        await CcItemV2.create(name=None)
    await engine.execute("INSERT INTO cc_items (name, price) VALUES ('washer', 1)")
    washer = await CcItemV2.where(name="washer").first()
    assert (washer.qty, washer.active, washer.note) == (5, True, None)  # the new defaults

    await run(downgrade)
    assert await MigrationDiff.generate_diff([CcItemV1]) == ([], [])
    assert sorted(i.name for i in await CcItemV1.all()) == ["bolt", "nut", "washer"]
    assert (await CcItemV1.where(name="bolt").first()).price == 2.0


class CcParent(Model):
    __tablename__ = "cc_all"
    label = StringField(nullable=False, default="x")


class CcAll(Model):  # every field type, to check that nothing is reported as changed
    __tablename__ = "cc_events"
    title = StringField(nullable=False, default="it's \\\\ a \"quote\"")
    count = IntegerField(default=-1)
    ratio = FloatField(default=0.25)
    flag = BooleanField(nullable=False, default=True)
    off = BooleanField(default=False)
    at = DateTimeField()
    data = JSONField(default={"a": 1})
    parent_id = ForeignKeyField(CcParent, on_delete="SET NULL")
    code = StringField(unique=True)


@pytest.mark.asyncio
async def test_no_false_changes_for_any_field_type(engine):
    await migrate([CcParent, CcAll])
    with warnings.catch_warnings():
        warnings.simplefilter("error", MigrationWarning)
        assert await MigrationDiff.generate_diff([CcParent, CcAll]) == ([], [])
    assert (await columns("cc_events"))["title"].default == 'it\'s \\\\ a "quote"'


class CcParentV1(Model):
    __tablename__ = "cc_parents"
    name = StringField()


class CcParentV2(Model):
    __tablename__ = "cc_parents"
    name = StringField(default="unnamed")  # forces a rebuild on SQLite


class CcChild(Model):
    __tablename__ = "cc_children"
    parent_id = ForeignKeyField(CcParentV1, on_delete="CASCADE", nullable=False)


@pytest.mark.asyncio
async def test_rebuilding_a_referenced_table_keeps_the_rows_that_reference_it(engine, tmp_path):
    runner = MigrationRunner(str(tmp_path))
    await runner.make_migration("v1", [CcParentV1, CcChild])
    await runner.migrate()
    parent = await CcParentV1.create(name="p")
    await CcChild.create(parent_id=parent.id)
    await CcChild.create(parent_id=parent.id)

    path = await runner.make_migration("v2", [CcParentV2, CcChild])
    if engine.dialect == "sqlite":
        assert "SQLITE_REBUILT_TABLES = ['cc_parents']" in open(path).read()
    await runner.migrate()
    assert await CcChild.query().count() == 2  # dropping the old table did not cascade
    await runner.rollback()  # rebuilt back
    assert await CcChild.query().count() == 2
    await CcParentV1.where(id=parent.id).delete()
    assert await CcChild.query().count() == 0  # the foreign key still works
    if engine.dialect == "sqlite":
        assert (await engine.fetch_one("PRAGMA foreign_keys"))["foreign_keys"] == 1


class CcCodeV1(Model):
    __tablename__ = "cc_codes"
    parent_id = IntegerField()


class CcCodeV2(Model):
    __tablename__ = "cc_codes"
    parent_id = ForeignKeyField(CcParentV1)


@pytest.mark.asyncio
async def test_new_foreign_key_on_orphaned_rows_changes_nothing(engine, tmp_path):
    runner = MigrationRunner(str(tmp_path))
    await runner.make_migration("v1", [CcParentV1, CcCodeV1])
    await runner.migrate()
    await CcCodeV1.create(parent_id=999)  # no such parent
    await runner.make_migration("v2", [CcParentV1, CcCodeV2])
    with pytest.raises(Exception, match="(?i)foreign key|reference"):
        await runner.migrate()
    assert len(await runner.applied()) == 1  # v2 not recorded
    assert await SchemaExtractor.extract_foreign_keys("cc_codes") == {}
    assert await CcCodeV1.query().count() == 1


class CcStepV1(Model):
    __tablename__ = "cc_items"
    name = StringField()


class CcStepV2(Model):
    __tablename__ = "cc_items"
    name = StringField()
    code = StringField(nullable=False)  # added to a table with rows


@pytest.mark.asyncio
async def test_not_null_column_in_two_steps(engine, tmp_path):
    runner = MigrationRunner(str(tmp_path))
    await runner.make_migration("v1", [CcStepV1])
    await runner.migrate()
    await CcStepV1.create(name="a")

    await runner.make_migration("add code", [CcStepV2])
    await runner.migrate()
    assert (await columns("cc_items"))["code"].nullable is True  # existing rows have no value yet

    await runner.make_migration("code not null", [CcStepV2])  # the model still says NOT NULL
    with pytest.raises(Exception):
        await runner.migrate()  # NULLs left: refused, nothing changed
    assert (await columns("cc_items"))["code"].nullable is True
    await engine.execute("UPDATE cc_items SET code = 'A1'")
    await runner.migrate()
    assert (await columns("cc_items"))["code"].nullable is False
    assert await MigrationDiff.generate_diff([CcStepV2]) == ([], [])


class CcEvent(Model):
    __tablename__ = "cc_events"
    created_at = DateTimeField()


@pytest.mark.asyncio
async def test_expression_defaults_are_left_alone(engine):
    pk = {"mysql": "INT AUTO_INCREMENT PRIMARY KEY", "postgres": "SERIAL PRIMARY KEY"}.get(
        engine.dialect, "INTEGER PRIMARY KEY AUTOINCREMENT")
    stamp = "TIMESTAMP" if engine.dialect == "postgres" else "DATETIME"
    await engine.execute(f"CREATE TABLE cc_events (id {pk}, created_at {stamp} DEFAULT CURRENT_TIMESTAMP)")
    assert (await columns("cc_events"))["created_at"].default is EXPRESSION
    assert await MigrationDiff.generate_diff([CcEvent]) == ([], [])


@pytest.mark.asyncio
async def test_sqlite_rebuild_keeps_hand_made_indexes_and_skips_views(engine):
    if engine.dialect != "sqlite":
        pytest.skip("SQLite table rebuilds")
    await migrate([CcItemV1])
    await engine.execute("CREATE INDEX hand_made ON cc_items (name, qty)")
    await migrate([CcItemV2])
    assert "hand_made" in await SchemaExtractor.extract_indexes("cc_items")

    await engine.execute("CREATE VIEW cc_view AS SELECT name FROM cc_items")
    with pytest.warns(MigrationWarning, match="views use the table"):
        assert await MigrationDiff.generate_diff([CcItemV1]) == ([], [])


def test_type_normalization():
    sqlite = [canonical_type(t, "sqlite") for t in ("VARCHAR(255)", "TEXT", "integer", "BIGINT", "DOUBLE", "BOOLEAN", "")]
    assert sqlite == ["TEXT", "TEXT", "INTEGER", "INTEGER", "REAL", "NUMERIC", "BLOB"]
    mysql = [canonical_type(t, "mysql") for t in ("int(11)", "INTEGER", "bigint(20)", "tinyint(1)", "tinyint(4)",
                                                  "REAL", "double", "BOOLEAN", "varchar(255)", "VARCHAR( 255 )")]
    assert mysql == ["INT", "INT", "BIGINT", "TINYINT(1)", "TINYINT", "DOUBLE", "DOUBLE", "TINYINT(1)",
                     "VARCHAR(255)", "VARCHAR(255)"]
    postgres = [canonical_type(t, "postgres") for t in ("integer", "INT4", "character varying(255)", "VARCHAR(255)",
                                                        "timestamp without time zone", "TIMESTAMP", "float8",
                                                        "DOUBLE PRECISION", "bool", "jsonb")]
    assert postgres == ["INTEGER", "INTEGER", "VARCHAR(255)", "VARCHAR(255)", "TIMESTAMP", "TIMESTAMP",
                        "DOUBLE PRECISION", "DOUBLE PRECISION", "BOOLEAN", "JSONB"]


class CcLegacy(Model):
    __tablename__ = "cc_items"
    name = StringField()
    qty = IntegerField()
    price = FloatField()


@pytest.mark.asyncio
async def test_existing_sqlite_table_with_other_type_names(engine):
    if engine.dialect != "sqlite":
        pytest.skip("SQLite type affinity")
    # A table made by hand: other spellings, same storage (type affinity).
    await engine.execute("CREATE TABLE cc_items (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, "
                         "qty BIGINT, price DOUBLE)")
    assert await MigrationDiff.generate_diff([CcLegacy]) == ([], [])
