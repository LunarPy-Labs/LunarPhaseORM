"""Phase 7: UNION / INTERSECT / EXCEPT, CTEs (incl. recursive) and JSON path queries."""
import pytest
import pytest_asyncio

from lunarphase import (
    Count,
    IntegerField,
    JSONField,
    Model,
    StringField,
    Sum,
    create_engine,
)


class SxUser(Model):
    __tablename__ = "sx_users"
    name = StringField()
    city = StringField()
    age = IntegerField()


class SxCategory(Model):
    __tablename__ = "sx_categories"
    name = StringField()
    parent_id = IntegerField()


class SxProduct(Model):
    __tablename__ = "sx_products"
    name = StringField()
    attrs = JSONField()


SCHEMA = [
    "CREATE TABLE sx_users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, city TEXT, age INTEGER)",
    "CREATE TABLE sx_categories (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, parent_id INTEGER)",
    "CREATE TABLE sx_products (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, attrs JSON)",
]


@pytest_asyncio.fixture
async def engine():
    eng = create_engine("sqlite:///:memory:")
    for ddl in SCHEMA:
        await eng.execute(ddl)
    await SxUser.bulk_create([
        {"name": "Ada", "city": "Paris", "age": 36},
        {"name": "Bob", "city": "Oslo", "age": 17},
        {"name": "Cy", "city": "Paris", "age": 25},
        {"name": "Di", "city": "Rome", "age": 52},
    ])
    # electronics > computers > laptops ; electronics > phones ; garden
    root = await SxCategory.create(name="electronics")
    computers = await SxCategory.create(name="computers", parent_id=root.id)
    await SxCategory.create(name="laptops", parent_id=computers.id)
    await SxCategory.create(name="phones", parent_id=root.id)
    await SxCategory.create(name="garden")
    await SxProduct.bulk_create([
        {"name": "lamp", "attrs": {"color": "red", "price": 25, "dims": {"w": 10}, "tags": ["home", "light"], "eco": True}},
        {"name": "desk", "attrs": {"color": "brown", "price": 120.5, "dims": {"w": 140}, "tags": ["office"], "eco": False}},
        {"name": "pen", "attrs": {"color": "red", "price": 2, "dims": None, "tags": []}},
        {"name": "rock", "attrs": {}},
    ])
    return eng


def names(rows):
    return sorted(r.name for r in rows)


# ---------------------------------------------------------------------------
# Set operations
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_union_intersect_except(engine):
    paris = SxUser.where(city="Paris")
    adults = SxUser.where(SxUser.age >= 30)

    assert names(await paris.union(adults).all()) == ["Ada", "Cy", "Di"]
    assert len(await paris.union_all(adults).all()) == 4  # Ada appears twice
    assert names(await paris.intersect(adults).all()) == ["Ada"]
    assert names(await paris.except_(adults).all()) == ["Cy"]
    assert await paris.union(adults).count() == 3


@pytest.mark.asyncio
async def test_compound_order_limit_and_member_wrapping(engine):
    youngest_paris = SxUser.where(city="Paris").order_by("age").limit(1)  # needs wrapping in SQLite
    oldest = SxUser.query().order_by("age", "desc").limit(1)
    q = youngest_paris.union(oldest).order_by("age")
    sql, _ = q._compile_sql()
    assert sql.startswith("SELECT * FROM (SELECT * FROM sx_users WHERE sx_users.city = ? ORDER BY age ASC LIMIT 1)")
    assert [u.name for u in await q.all()] == ["Cy", "Di"]
    assert [u.name for u in await youngest_paris.union(oldest).order_by("age", "desc").limit(1).all()] == ["Di"]
    assert (await SxUser.where(city="Rome").union(SxUser.where(city="Oslo")).order_by(SxUser.name).first()).name == "Bob"


@pytest.mark.asyncio
async def test_operators_apply_left_to_right(engine):
    # (Paris UNION Oslo) INTERSECT adults -> Ada only; with SQL precedence on
    # Postgres/MySQL it would be Paris UNION (Oslo INTERSECT adults).
    q = SxUser.where(city="Paris").union(SxUser.where(city="Oslo")).intersect(SxUser.where(SxUser.age >= 30))
    assert "SELECT * FROM (" in q._compile_sql()[0]
    assert names(await q.all()) == ["Ada"]


@pytest.mark.asyncio
async def test_compound_as_subquery_and_values(engine):
    ids = SxUser.query().select("id").where(city="Rome").union(SxUser.query().select("id").where(city="Oslo"))
    assert names(await SxUser.where(SxUser.id.in_(ids)).all()) == ["Bob", "Di"]
    rows = await SxUser.query().select("city").where(city="Paris").union(
        SxUser.query().select("city").where(city="Rome")
    ).order_by("city").values()
    assert rows == [{"city": "Paris"}, {"city": "Rome"}]


def test_compound_validation():
    with pytest.raises(TypeError):
        SxUser.query().union("SELECT 1")
    with pytest.raises(ValueError):
        SxUser.query().union()
    with pytest.raises(ValueError):
        SxUser.query().union(SxUser.query()).order_by("users.name")  # result columns are bare names


# ---------------------------------------------------------------------------
# CTEs
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cte_as_source_join_and_subquery(engine):
    adults = SxUser.where(SxUser.age >= 18).cte("adults")

    q = SxUser.query().from_cte(adults).where(SxUser.city == "Paris").order_by("name")
    sql, params = q._compile_sql()
    assert sql.startswith("WITH adults AS (SELECT * FROM sx_users WHERE sx_users.age >= ?) SELECT * FROM adults AS sx_users")
    assert params == [18, "Paris"]  # CTE parameters come first, as in the SQL text
    assert [u.name for u in await q.all()] == ["Ada", "Cy"]

    joined = SxUser.query().join(adults, on=adults.c.id == SxUser.id).where(adults.c.city == "Paris")
    assert names(await joined.all()) == ["Ada", "Cy"]

    assert names(await SxUser.where(SxUser.id.in_(adults.select("id"))).where(city="Paris").all()) == ["Ada", "Cy"]
    assert await SxUser.query().from_cte(adults).count() == 3


@pytest.mark.asyncio
async def test_recursive_cte_walks_a_tree(engine):
    root = await SxCategory.where(name="electronics").first()
    tree = SxCategory.where(SxCategory.id == root.id).cte("tree", recursive=True)
    tree = tree.union_all(SxCategory.query().join(tree, on=SxCategory.parent_id == tree.c.id))

    q = SxCategory.query().from_cte(tree).order_by("id")
    sql, _ = q._compile_sql()
    assert sql.startswith("WITH RECURSIVE tree AS (SELECT * FROM sx_categories WHERE sx_categories.id = ? UNION ALL")
    assert "SELECT * FROM (" not in sql  # the recursive member must not be wrapped (Postgres rejects it)
    assert [c.name for c in await q.all()] == ["electronics", "computers", "laptops", "phones"]
    assert await SxCategory.query().from_cte(tree).count() == 4


def test_cte_validation():
    with pytest.raises(ValueError):
        SxUser.query().cte("bad name")
    with pytest.raises(TypeError):
        SxUser.query().with_cte("adults")
    a = SxUser.where(city="Paris").cte("x")
    b = SxUser.where(city="Rome").cte("x")
    with pytest.raises(ValueError, match="Two different CTEs"):
        SxUser.query().with_cte(a, b)


# ---------------------------------------------------------------------------
# JSON paths
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_json_path_comparisons(engine):
    attrs = SxProduct.attrs
    assert names(await SxProduct.where(attrs["color"] == "red").all()) == ["lamp", "pen"]
    assert names(await SxProduct.where(attrs["price"] > 20).all()) == ["desk", "lamp"]  # numeric, not text
    assert names(await SxProduct.where(attrs["dims"]["w"] >= 100).all()) == ["desk"]
    assert names(await SxProduct.where(attrs["tags"][0] == "home").all()) == ["lamp"]
    assert names(await SxProduct.where(attrs["eco"] == True).all()) == ["lamp"]  # noqa: E712
    assert names(await SxProduct.where(attrs["color"].in_(["brown", "red"])).all()) == ["desk", "lamp", "pen"]
    assert names(await SxProduct.where(attrs["color"].not_in(["red"])).all()) == ["desk"]
    assert names(await SxProduct.where(attrs["price"].between(2, 25)).all()) == ["lamp", "pen"]
    assert names(await SxProduct.where(attrs["color"].like("b%")).all()) == ["desk"]


@pytest.mark.asyncio
async def test_json_path_null_handling(engine):
    # missing key and explicit JSON null both count as null
    assert names(await SxProduct.where(SxProduct.attrs["dims"] == None).all()) == ["pen", "rock"]  # noqa: E711
    assert names(await SxProduct.where(SxProduct.attrs["dims"].is_not_null()).all()) == ["desk", "lamp"]
    assert names(await SxProduct.where(SxProduct.attrs["missing"]["deep"].is_null()).all()) == ["desk", "lamp", "pen", "rock"]


@pytest.mark.asyncio
async def test_json_path_select_order_group_and_aggregate(engine):
    rows = await (
        SxProduct.query()
        .where(SxProduct.attrs["price"].is_not_null())
        .order_by(SxProduct.attrs["price"], "desc")
        .values("name", SxProduct.attrs["price"], SxProduct.attrs["dims"].as_("dims"),
                SxProduct.attrs["tags"], SxProduct.attrs["eco"])
    )
    assert rows == [
        {"name": "desk", "attrs_price": 120.5, "dims": {"w": 140}, "attrs_tags": ["office"], "attrs_eco": False},
        {"name": "lamp", "attrs_price": 25, "dims": {"w": 10}, "attrs_tags": ["home", "light"], "attrs_eco": True},
        {"name": "pen", "attrs_price": 2, "dims": None, "attrs_tags": [], "attrs_eco": None},
    ]

    by_color = await (
        SxProduct.query()
        .where(SxProduct.attrs["color"].is_not_null())
        .group_by(SxProduct.attrs["color"])
        .order_by(SxProduct.attrs["color"])
        .values(SxProduct.attrs["color"].as_("color"), Count(), Sum(SxProduct.attrs["price"]).as_("total"))
    )
    assert by_color == [{"color": "brown", "count": 1, "total": 120.5}, {"color": "red", "count": 2, "total": 27}]
    assert await SxProduct.query().group_by(SxProduct.attrs["color"]).count() == 3  # red, brown, (none)


def test_json_path_validation():
    with pytest.raises(ValueError):
        SxProduct.attrs["bad'key"]
    with pytest.raises(ValueError):
        SxProduct.attrs["tags"][-1]
    with pytest.raises(TypeError):
        SxProduct.attrs[1.5]
    with pytest.raises(ValueError):
        SxProduct.attrs["color"].as_("x; DROP TABLE y")
