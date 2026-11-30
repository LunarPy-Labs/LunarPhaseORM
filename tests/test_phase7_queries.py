"""Phase 7 query features: OR/NOT, aggregates & grouping, bulk writes, raw SQL and subqueries."""
from datetime import datetime
from unittest.mock import patch

import pytest
import pytest_asyncio

import lunarphase.core.model as model_module
from lunarphase import (
    Avg,
    Count,
    DateTimeField,
    FloatField,
    HasMany,
    IntegerField,
    JSONField,
    Max,
    Min,
    Model,
    PrimaryKeyField,
    Raw,
    StringField,
    Sum,
    UnitOfWork,
    and_,
    create_engine,
    not_,
    or_,
)


class P7Customer(Model):
    __tablename__ = "p7_customers"
    id = PrimaryKeyField()
    name = StringField(nullable=False)
    city = StringField()
    vip = IntegerField(default=0)
    orders = HasMany(lambda: P7Order, foreign_key="customer_id")


class P7Order(Model):
    __tablename__ = "p7_orders"
    id = PrimaryKeyField()
    customer_id = IntegerField()
    total = FloatField()
    status = StringField()
    views = IntegerField(default=0)
    meta = JSONField()
    placed = DateTimeField()


class P7Code(Model):
    __tablename__ = "p7_codes"
    code = StringField(primary_key=True)
    label = StringField()


SCHEMA = [
    "CREATE TABLE p7_customers (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, city TEXT, vip INTEGER DEFAULT 0)",
    "CREATE TABLE p7_orders (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, total REAL, status TEXT,"
    " views INTEGER DEFAULT 0, meta JSON, placed DATETIME)",
    "CREATE TABLE p7_codes (code TEXT PRIMARY KEY, label TEXT)",
]


@pytest_asyncio.fixture
async def engine():
    eng = create_engine("sqlite:///:memory:")
    for ddl in SCHEMA:
        await eng.execute(ddl)
    return eng


@pytest_asyncio.fixture
async def shop(engine):
    """3 customers; Ada has 3 orders, Bob 1, Cy none."""
    ada = await P7Customer.create(name="Ada", city="Paris", vip=1)
    bob = await P7Customer.create(name="Bob", city="Oslo")
    cy = await P7Customer.create(name="Cy", city="Paris")
    for total, status in ((10.0, "paid"), (20.0, "paid"), (5.0, "refunded")):
        await P7Order.create(customer_id=ada.id, total=total, status=status)
    await P7Order.create(customer_id=bob.id, total=100.0, status="paid")
    return ada, bob, cy


def names(rows):
    return sorted(r.name for r in rows)


# ---------------------------------------------------------------------------
# OR / NOT / grouping
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_or_not_and_grouping(shop):
    rows = await P7Customer.where((P7Customer.city == "Oslo") | (P7Customer.vip == 1)).all()
    assert names(rows) == ["Ada", "Bob"]

    rows = await P7Customer.where(~(P7Customer.city == "Paris")).all()
    assert names(rows) == ["Bob"]

    # AND binds the OR group: city = Paris AND (vip = 1 OR name = Cy)
    q = P7Customer.where(P7Customer.city == "Paris").where((P7Customer.vip == 1) | (P7Customer.name == "Cy"))
    sql, params = q._compile_sql()
    assert sql.endswith(
        "WHERE p7_customers.city = ? AND (p7_customers.vip = ? OR p7_customers.name = ?)"
    )
    assert params == ["Paris", 1, "Cy"]
    assert names(await q.all()) == ["Ada", "Cy"]

    assert names(await P7Customer.where(or_(P7Customer.name == "Ada", P7Customer.name == "Bob")).all()) == ["Ada", "Bob"]
    assert names(await P7Customer.where(and_(P7Customer.city == "Paris", not_(P7Customer.vip == 1))).all()) == ["Cy"]


@pytest.mark.asyncio
async def test_or_where(shop):
    q = P7Customer.where(city="Oslo").or_where(name="Cy")
    sql, _ = q._compile_sql()
    assert sql.endswith("WHERE p7_customers.city = ? OR p7_customers.name = ?")
    assert names(await q.all()) == ["Bob", "Cy"]

    # A later where() applies to the whole OR group
    q2 = q.where(P7Customer.vip == 0)
    assert q2._compile_sql()[0].endswith(
        "WHERE (p7_customers.city = ? OR p7_customers.name = ?) AND p7_customers.vip = ?"
    )
    assert names(await q2.all()) == ["Bob", "Cy"]
    assert names(await P7Customer.query().or_where(name="Ada").all()) == ["Ada"]


def test_python_boolean_operators_are_rejected():
    with pytest.raises(TypeError, match="no truth value"):
        P7Customer.where((P7Customer.vip == 1) and (P7Customer.city == "Paris"))
    with pytest.raises(TypeError, match="no truth value"):
        if P7Customer.vip == 1:
            pass


@pytest.mark.asyncio
async def test_more_operators(shop):
    assert names(await P7Customer.where(P7Customer.name.not_in(["Ada", "Bob"])).all()) == ["Cy"]
    assert names(await P7Customer.where(P7Customer.name.not_like("A%")).all()) == ["Bob", "Cy"]
    assert await P7Order.where(P7Order.total.between(10, 20)).count() == 2
    # column-to-column comparison and arithmetic
    assert await P7Order.where(P7Order.total > P7Order.views).count() == 4
    assert await P7Order.where(P7Order.total * 2 >= 40).count() == 2


# ---------------------------------------------------------------------------
# Aggregates and grouping
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_scalar_aggregates(shop):
    paid = P7Order.where(status="paid")
    assert await paid.sum(P7Order.total) == 130.0
    assert await paid.avg("total") == pytest.approx(130.0 / 3)
    assert await paid.min(P7Order.total) == 10.0
    assert await paid.max(P7Order.total) == 100.0
    assert await P7Order.where(status="lost").sum(P7Order.total) is None


@pytest.mark.asyncio
async def test_group_by_having_and_values(shop):
    ada, bob, _ = shop
    rows = await (
        P7Order.query()
        .select(P7Order.customer_id, Sum(P7Order.total).as_("spent"), Count())
        .where(status="paid")
        .group_by(P7Order.customer_id)
        .having(Sum(P7Order.total) > 25)
        .order_by("spent", "desc")
        .values()
    )
    assert rows == [
        {"customer_id": bob.id, "spent": 100.0, "count": 1},
        {"customer_id": ada.id, "spent": 30.0, "count": 2},
    ]

    rows = await P7Order.query().group_by("status").order_by("status").values("status", Count(), Avg(P7Order.total))
    assert [(r["status"], r["count"]) for r in rows] == [("paid", 3), ("refunded", 1)]
    assert set(rows[0]) == {"status", "count", "avg_total"}  # default aliases

    rows = await P7Order.query().values(Min(P7Order.total), Max("total"), Count(P7Order.customer_id, distinct=True))
    assert rows == [{"min_total": 5.0, "max_total": 100.0, "count_customer_id": 2}]

    by_count = await P7Order.query().group_by("customer_id").order_by(Count(), "desc").values("customer_id", Count())
    assert by_count[0] == {"customer_id": ada.id, "count": 3}


@pytest.mark.asyncio
async def test_count_respects_group_by_and_distinct(shop):
    assert await P7Order.query().count() == 4
    assert await P7Order.query().group_by("customer_id").count() == 2  # groups, not rows
    assert await P7Customer.query().select("city").distinct().count() == 2
    assert await P7Customer.query().select("city").distinct().order_by("city").values() == [
        {"city": "Oslo"}, {"city": "Paris"},
    ]
    items, total, pages = await P7Order.query().select("status").group_by("status").paginate(page=1, per_page=1)
    assert (total, pages, len(items)) == (2, 2, 1)


def test_grouped_scalar_aggregate_is_rejected():
    with pytest.raises(ValueError, match="values"):
        import asyncio
        asyncio.run(P7Order.query().group_by("status").sum(P7Order.total))


def test_aggregate_validation():
    with pytest.raises(ValueError):
        Sum(P7Order.total).as_("total; DROP TABLE x")
    with pytest.raises(ValueError):
        Sum(None)
    with pytest.raises(ValueError):
        P7Order.query().select(Sum("total; DROP TABLE x"))


# ---------------------------------------------------------------------------
# Bulk writes
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_bulk_create_sets_primary_keys_and_converts_values(engine):
    placed = datetime(2026, 11, 30, 9, 0, 0)
    created = await P7Order.bulk_create(
        [P7Order(customer_id=1, total=1.5, meta={"n": i}, placed=placed) for i in range(5)]
        + [{"customer_id": 2, "total": 3.0}],
        batch_size=2,
    )
    assert [o.id for o in created] == [1, 2, 3, 4, 5, 6]
    assert all(o._persisted and not o.is_dirty for o in created)
    loaded = await P7Order.where(id=3).first()
    assert loaded.meta == {"n": 2} and loaded.placed == placed and loaded.views == 0

    created[0].total = 9.0  # instances are usable afterwards
    await created[0].save()
    assert (await P7Order.where(id=1).first()).total == 9.0


@pytest.mark.asyncio
async def test_bulk_create_on_sqlite_without_returning(engine):
    with patch.object(model_module.sqlite3, "sqlite_version_info", (3, 34, 0)):
        created = await P7Customer.bulk_create([{"name": "A"}, {"name": "B"}])
    assert [c.id for c in created] == [1, 2]


@pytest.mark.asyncio
async def test_bulk_create_explicit_keys_atomic_and_validated(engine):
    await P7Code.bulk_create([P7Code(code="a", label="A"), P7Code(code="b", label="B")])
    assert await P7Code.query().count() == 2

    with pytest.raises(Exception):
        await P7Code.bulk_create([P7Code(code="c"), P7Code(code="a")])  # duplicate key
    assert await P7Code.where(code="c").count() == 0  # whole batch rolled back

    with pytest.raises(ValueError, match="all objects or none"):
        await P7Customer.bulk_create([P7Customer(id=10, name="x"), P7Customer(name="y")])
    assert await P7Customer.bulk_create([]) == []


@pytest.mark.asyncio
async def test_query_update_and_delete(shop):
    ada, bob, cy = shop
    assert await P7Order.where(status="paid").update(status="settled", meta={"by": "batch"}) == 3
    assert await P7Order.where(status="settled").count() == 3
    assert (await P7Order.where(customer_id=bob.id).first()).meta == {"by": "batch"}

    assert await P7Order.where(customer_id=ada.id).update(views=P7Order.views + 5) == 3
    assert await P7Order.where(customer_id=ada.id).sum(P7Order.views) == 15

    assert await P7Customer.where(P7Customer.city == "Paris").delete() == 2
    assert names(await P7Customer.all()) == ["Bob"]
    assert await P7Customer.where(name="nobody").delete() == 0

    with pytest.raises(ValueError, match="no field"):
        await P7Order.query().update(nonexistent=1)
    with pytest.raises(ValueError, match="order_by"):
        await P7Order.query().order_by("id").delete()


@pytest.mark.asyncio
async def test_stored_instance_without_primary_key_cannot_be_saved(engine):
    orphan = P7Customer.hydrate({"name": "no id"})  # e.g. bulk_create on MySQL
    orphan.name = "changed"
    with pytest.raises(ValueError, match="reload"):
        await orphan.save()
    with pytest.raises(ValueError, match="reload"):
        await orphan.delete()


# ---------------------------------------------------------------------------
# Subqueries, joins and raw SQL
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_subqueries(shop):
    big_spenders = P7Order.query().select(P7Order.customer_id).where(P7Order.total >= 20)
    q = P7Customer.where(P7Customer.city == "Paris").where(P7Customer.id.in_(big_spenders))
    sql, params = q._compile_sql()
    assert "p7_customers.id IN (SELECT p7_orders.customer_id FROM p7_orders WHERE p7_orders.total >= ?)" in sql
    assert params == ["Paris", 20]  # parameters follow their position in the SQL text
    assert names(await q.all()) == ["Ada"]

    without_orders = P7Customer.where(P7Customer.id.not_in(P7Order.query().select("customer_id")))
    assert names(await without_orders.all()) == ["Cy"]


@pytest.mark.asyncio
async def test_join_with_condition(shop):
    q = (
        P7Customer.query()
        .join(P7Order, on=P7Order.customer_id == P7Customer.id)
        .where(P7Order.status == "refunded")
    )
    sql, _ = q._compile_sql()
    assert "INNER JOIN p7_orders ON p7_orders.customer_id = p7_customers.id" in sql
    assert names(await q.all()) == ["Ada"]

    spent = await (
        P7Customer.query()
        .join(P7Order, on=P7Order.customer_id == P7Customer.id, join_type="left")
        .group_by(P7Customer.name)
        .order_by("name")
        .values(P7Customer.name, Count(P7Order.id).as_("orders"))
    )
    assert spent == [{"name": "Ada", "orders": 3}, {"name": "Bob", "orders": 1}, {"name": "Cy", "orders": 0}]


@pytest.mark.asyncio
async def test_raw_condition_and_raw_query(shop):
    assert names(await P7Customer.where(Raw("lower(name) = ?", "ada") | (P7Customer.name == "Cy")).all()) == ["Ada", "Cy"]

    rows = await P7Customer.raw("SELECT * FROM p7_customers WHERE city = ? ORDER BY name", ["Paris"])
    assert [r.name for r in rows] == ["Ada", "Cy"]
    assert all(r._persisted for r in rows)

    uow = UnitOfWork()
    async with uow.begin():
        a = (await P7Customer.raw("SELECT * FROM p7_customers WHERE name = ?", ["Ada"]))[0]
        b = await P7Customer.where(name="Ada").first()
        assert a is b  # raw() goes through the identity map inside a session

    with pytest.raises(TypeError):
        Raw(123)
