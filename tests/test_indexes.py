"""unique= / index= fields and __indexes__, created and changed by migrations.

Runs on SQLite, plus MySQL / PostgreSQL when LUNARPHASE_TEST_*_URL is set.
"""
import os

import pytest
import pytest_asyncio

from lunarphase import ForeignKeyField, Index, IntegerField, JSONField, Model, StringField, create_engine, get_engine
from lunarphase.migrations.diff import MigrationDiff
from lunarphase.migrations.schema import SchemaExtractor, index_name

ENGINES = [pytest.param("sqlite:///:memory:", id="sqlite")] + [
    pytest.param(os.environ[var], id=name)
    for name, var in (("mysql", "LUNARPHASE_TEST_MYSQL_URL"), ("postgres", "LUNARPHASE_TEST_POSTGRES_URL"))
    if os.environ.get(var)
]
TABLES = ["ix_profiles", "ix_people", "ix_users"]


class IxPerson(Model):
    __tablename__ = "ix_people"
    email = StringField(unique=True)
    tenant = IntegerField(index=True)
    last_name = StringField()
    first_name = StringField()
    __indexes__ = [
        Index("last_name", "first_name"),
        Index("tenant", "last_name", unique=True, name="people_tenant_name"),
    ]


# Versions of one table, as a model evolves.
class IxUserV1(Model):
    __tablename__ = "ix_users"
    email = StringField()
    city = StringField(index=True)
    nickname = StringField(index=True)


class IxUserV2(Model):
    __tablename__ = "ix_users"
    email = StringField(unique=True)  # new unique index
    city = StringField(unique=True)  # plain index -> unique
    # nickname dropped (its index must go first on SQLite)


class IxUser(Model):
    __tablename__ = "ix_users"
    email = StringField()


class IxProfile(Model):  # one-to-one through a unique foreign key
    __tablename__ = "ix_profiles"
    user_id = ForeignKeyField(IxUser, on_delete="CASCADE", unique=True)


@pytest_asyncio.fixture(params=ENGINES)
async def engine(request):
    engine = create_engine(request.param)
    for table in TABLES:
        await engine.execute(f"DROP TABLE IF EXISTS {table}")
    yield engine
    for table in TABLES:
        await engine.execute(f"DROP TABLE IF EXISTS {table}")


async def migrate(models):
    upgrade, downgrade = await MigrationDiff.generate_diff(models)
    for sql in upgrade:
        await get_engine().execute(sql)
    return upgrade, downgrade


async def run(statements):
    for sql in statements:
        await get_engine().execute(sql)


async def indexes(table):
    return {name: (spec.columns, spec.unique)
            for name, spec in (await SchemaExtractor.extract_indexes(table)).items()
            if not name.startswith("fk_")}  # MySQL's own index for a foreign key


async def assert_duplicate_rejected(coro):
    with pytest.raises(Exception, match="(?i)unique|duplicate"):
        await coro


def test_definitions():
    assert [(i.columns, i.unique, i.name) for i in IxPerson._indexes] == [
        (("email",), True, None), (("tenant",), False, None),
        (("last_name", "first_name"), False, None), (("tenant", "last_name"), True, "people_tenant_name"),
    ]
    with pytest.raises(TypeError, match="names no field 'missing'"):
        class Bad(Model):
            __tablename__ = "ix_bad"
            a = IntegerField()
            __indexes__ = [Index("missing")]
    with pytest.raises(TypeError, match="JSON column"):
        class BadJson(Model):
            __tablename__ = "ix_bad_json"
            data = JSONField()
            __indexes__ = [("data",)]
    with pytest.raises(ValueError, match="twice"):
        Index("a", "a")
    assert index_name("ix_people", ("last_name", "first_name"), False) == "ix_ix_people_last_name_first_name"
    assert len(index_name("t" * 40, ("c" * 40,), True)) <= 60


@pytest.mark.asyncio
async def test_new_table_gets_its_indexes(engine):
    upgrade, downgrade = await migrate([IxPerson])
    assert await indexes("ix_people") == {
        "uq_ix_people_email": (("email",), True),
        "ix_ix_people_tenant": (("tenant",), False),
        "ix_ix_people_last_name_first_name": (("last_name", "first_name"), False),
        "people_tenant_name": (("tenant", "last_name"), True),
    }
    assert await MigrationDiff.generate_diff([IxPerson]) == ([], [])

    await IxPerson.create(email="a@x", tenant=1, last_name="Lovelace")
    await assert_duplicate_rejected(IxPerson.create(email="a@x", tenant=2, last_name="Other"))
    await IxPerson.create(email="b@x", tenant=2, last_name="Lovelace")  # same name, other tenant
    await assert_duplicate_rejected(IxPerson.create(email="c@x", tenant=2, last_name="Lovelace"))
    await IxPerson.create(email=None, tenant=3)  # NULLs do not collide
    await IxPerson.create(email=None, tenant=4)

    await run(downgrade)
    assert (await SchemaExtractor.extract_from_db("ix_people"))["columns"] == {}


@pytest.mark.asyncio
async def test_changing_indexes_of_an_existing_table(engine):
    await migrate([IxUserV1])
    await get_engine().execute("CREATE INDEX hand_made ON ix_users (email)")  # not managed: left alone
    before = await indexes("ix_users")

    upgrade, downgrade = await migrate([IxUserV2])
    assert await indexes("ix_users") == {
        "uq_ix_users_email": (("email",), True),
        "uq_ix_users_city": (("city",), True),
        "hand_made": (("email",), False),
    }
    assert set((await SchemaExtractor.extract_from_db("ix_users"))["columns"]) == {"id", "email", "city"}
    assert await MigrationDiff.generate_diff([IxUserV2]) == ([], [])
    await IxUserV2.create(email="a@x", city="Paris")
    await assert_duplicate_rejected(IxUserV2.create(email="b@x", city="Paris"))
    await IxUserV2.where(email="a@x").delete()

    await run(downgrade)
    assert await indexes("ix_users") == before
    assert set((await SchemaExtractor.extract_from_db("ix_users"))["columns"]) == {"id", "email", "city", "nickname"}


@pytest.mark.asyncio
async def test_unique_foreign_key_for_one_to_one(engine):
    await migrate([IxUser, IxProfile])
    assert await indexes("ix_profiles") == {"uq_ix_profiles_user_id": (("user_id",), True)}
    assert await MigrationDiff.generate_diff([IxUser, IxProfile]) == ([], [])
    user = await IxUser.create(email="a@x")
    await IxProfile.create(user_id=user.id)
    await assert_duplicate_rejected(IxProfile.create(user_id=user.id))
