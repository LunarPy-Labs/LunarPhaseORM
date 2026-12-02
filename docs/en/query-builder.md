# Querying

This guide covers every way to read and change rows with queries: filtering, sorting, pages, aggregates, bulk writes, joins, subqueries, raw SQL, set operations, common table expressions and JSON paths.

!!! tip "New to LunarPhaseORM?"

    [Chapter 4](tutorial/04-finding-data.md) of the tutorial introduces queries step by step.

The examples use this model:

```python
from lunarphase import IntegerField, Model, StringField

class User(Model):
    name = StringField()
    email = StringField()
    age = IntegerField()
```

---

## Starting and running a query

A query starts from the model and runs when you `await` one of its execution methods:

```python
adults = User.where(User.age >= 18)                     # nothing runs yet
oldest = await adults.order_by("age", "desc").first()   # runs one SELECT
everyone = await adults.all()                            # `adults` is unchanged: still all adults
```

- `User.query()` starts a query over all rows; `User.where(...)`, `User.select(...)`, `User.order_by(...)` and `User.with_relations(...)` start one with that part already added. `await User.all()` and `await User.first()` are shortcuts.
- **Queries are immutable.** Every method returns a new query, so a base query can be reused safely.
- **Input is validated.** Column names, sort directions, join types and `limit` / `offset` values are checked (`ValueError` / `TypeError` on invalid input), so they cannot be used for SQL injection. Values are always sent as bound parameters.

### Execution methods

| Method | Returns | Description |
|---|---|---|
| `.all()` | `List[User]` | every matching row, as objects |
| `.first()` | `Optional[User]` | the first matching row, or `None` |
| `.count()` | `int` | how many rows match (`SELECT COUNT(*)`) |
| `.exists()` | `bool` | whether at least one row matches |
| `.paginate(page, per_page)` | `(items, total, pages)` | one page of rows, the number of matching rows, the number of pages |
| `.values(*columns)` | `List[dict]` | plain dictionaries, for aggregates and grouped queries |
| `.sum(col)`, `.avg(col)`, `.min(col)`, `.max(col)` | a value | one aggregate over the matching rows (`None` if no rows) |
| `.update(**values)` | `int` | `UPDATE` the matching rows; returns how many matched |
| `.delete()` | `int` | `DELETE` the matching rows; returns how many were deleted |

---

## Filtering

`where()` takes conditions, written with the model's fields, and keyword arguments for equality:

```python
await User.where(User.age >= 18).all()                       # a condition
await User.where(User.age >= 18, User.name != "Admin").all() # several: all must hold (AND)
await User.where(name="Alice", age=25).all()                  # keywords: equality
await User.where(id__in=[1, 2, 3, 4]).all()                   # keyword with __in
```

### Operators

| Condition | SQL |
|---|---|
| `User.age == 18`, `!=`, `<`, `<=`, `>`, `>=` | `=`, `!=`, `<`, `<=`, `>`, `>=` |
| `User.age.between(18, 65)` | `BETWEEN 18 AND 65` (both ends included) |
| `User.id.in_([1, 2])`, `User.id.not_in([...])` | `IN (...)`, `NOT IN (...)` |
| `User.email == None`, `User.email.is_null()` | `IS NULL` |
| `User.email != None`, `User.email.is_not_null()` | `IS NOT NULL` |
| `User.name.like("ad%")`, `.not_like(...)` | `LIKE`, with the database's own case rules |
| `User.name.ilike("ad%")`, `.not_ilike(...)` | case-insensitive `LIKE`, the same on every database |
| `User.email.lower() == "ada@example.com"`, `.upper()` | compares in lower / upper case |
| `Order.shipped_at > Order.created_at` | compares two columns |
| `Order.total * 2 > 100` | arithmetic ([below](#arithmetic)) |

- `where(email=None)`, `User.email == None` and `User.email.is_null()` all compile to `IS NULL`.
- An empty `in_([])` matches nothing (it compiles to `1 = 0`, which is valid on every database); `not_in([])` matches everything.
- In `like()` patterns, `%` matches any text and `_` one character.

### AND, OR, NOT

Conditions combine with `&` (AND), `|` (OR) and `~` (NOT). Python's `and` / `or` / `not` cannot be overloaded, so they raise `TypeError` on conditions. Wrap each comparison in parentheses, because `&` and `|` bind more tightly than `==` / `>`:

```python
from lunarphase import and_, or_, not_

# WHERE users.age >= ? AND (users.role = ? OR users.vip = ?)
users = await User.where(User.age >= 18).where((User.role == "admin") | (User.vip == True)).all()

# WHERE NOT (users.country = ?)
users = await User.where(~(User.country == "ID")).all()

# Functional style, handy when conditions are built dynamically
users = await User.where(or_(*[User.name == n for n in names])).all()

# or_where(): (everything so far) OR (new conditions)
users = await User.where(role="admin").or_where(vip=True).all()
```

### Text matching and case

```python
User.name.like("ad%")                        # the database's own case rules
User.name.ilike("ad%")                       # case-insensitive on every database
User.name.like("Ad%", case_sensitive=True)   # case-sensitive on every database
User.name.not_ilike("%test%")
User.email.lower() == "ada@example.com"      # case-insensitive equality
User.code.upper().in_(["AB", "CD"])
```

`like()` / `not_like()` without `case_sensitive` follow the database: case-insensitive on SQLite (ASCII letters) and on MySQL's default collations, case-sensitive on PostgreSQL. `ilike()` and `case_sensitive=True/False` give the same result everywhere, and `\` escapes `%` or `_` in them on every database (`ilike("100\\%")`). Compare `lower()` with a lowercase value. See [Database differences](database-differences.md).

### Arithmetic

`+`, `-`, `*` and `/` work on columns, values and other expressions, in conditions, sorting, `select()` and `update()`. `/` is true division on every database (`7 / 2` is `3.5`, as in Python), and dividing by zero gives `NULL` instead of an error.

### Raw conditions

`Raw` inserts SQL text as written, with its values bound separately:

```python
from lunarphase import Raw

users = await User.where(Raw("lower(email) = ?", email.lower())).all()
```

Raw SQL text is never escaped. Pass values only through the parameters, never by formatting them into the string.

---

## Sorting

```python
# ORDER BY age DESC, name ASC
users = await User.where(User.age >= 18).order_by("age", "desc").order_by("name").all()

# Expressions: case-insensitive name order, a computed value
users = await User.query().order_by(User.name.lower()).all()
items = await Item.query().order_by(Item.price / Item.weight, "desc").all()

# NULLs first or last, the same on every database
users = await User.query().order_by("last_login", "desc", nulls="last").all()
```

- `order_by(field, direction="asc", nulls=None)` takes a column name, a field, an aggregate, a JSON path or an expression. The direction is `"asc"` or `"desc"`.
- Without `nulls`, each database uses its own rule: SQLite and MySQL put NULLs first in ascending order, PostgreSQL puts them last.
- Without `order_by()`, the order of rows is up to the database.

## Limits, offsets and pages

```python
# LIMIT 10 OFFSET 20
users = await User.where(User.age >= 18).order_by("id").limit(10).offset(20).all()

# Page 2, 10 per page
items, total, pages = await User.where(User.age >= 18).order_by("id").paginate(page=2, per_page=10)
print(f"Page 2 of {pages} ({total} users)")
```

- `paginate()` runs a `COUNT(*)` and one `SELECT`. Pages start at 1; `per_page` defaults to 15.
- Sort before paginating, so every row appears on exactly one page.
- `offset()` without `limit()` works on every database.

## Selecting columns

```python
users = await User.select("id", "name").all()   # SELECT id, name FROM users
```

Columns that were not selected read as `None` on the objects, and saving the object leaves them unchanged. For plain dictionaries, use `values("id", "name")`.

## Joins

```python
# SELECT posts.* FROM posts INNER JOIN users ON posts.user_id = users.id WHERE users.active = ?
posts = await Post.query().join(User, on=Post.user_id == User.id).where(User.active == True).all()
```

`join(target, on, join_type="INNER")`: `on` is a condition (preferred) or a raw SQL string, inserted verbatim, so never build it from user input. `join_type` is `"inner"`, `"left"`, `"right"`, `"full"` or `"cross"`. The rows are objects of the query's model.

## Loading relations

`with_relations("posts", "posts.comments")` loads relations together with the rows. See [Relations](relations-and-batching.md#loading-in-advance-with_relations).

---

## Aggregates and grouping

```python
from lunarphase import Avg, Count, Max, Min, Sum

# One value
revenue = await Order.where(status="paid").sum(Order.total)

# Grouped rows as dicts: values() instead of all()
rows = await (
    Order.query()
    .select(Order.customer_id, Sum(Order.total).as_("spent"), Count())
    .where(status="paid")
    .group_by(Order.customer_id)
    .having(Sum(Order.total) > 100)
    .order_by("spent", "desc")
    .values()
)
# [{"customer_id": 7, "spent": 250.0, "count": 3}, ...]

# DISTINCT
cities = await User.query().select("city").distinct().values()
```

Aggregates are selected as `FUNC(column) AS alias`, so result keys are identical on every database. The default alias is `func_column` (`sum_total`; `count` for `Count()`), override it with `.as_("name")`. `Count(column, distinct=True)` counts distinct values. With `group_by()` or `distinct()`, `.count()` counts result rows (groups), not table rows.

Results have the same Python type on every database, in `values()` and in `sum()` / `avg()` / `min()` / `max()`:

| Aggregate | Result |
|---|---|
| `Count()` | `int` |
| `Avg(column)` | `float`, full precision (MySQL would otherwise round to 4 decimals) |
| `Sum(column)` | `int` over integer columns, `float` over float columns |
| `Min` / `Max` | the column's type (`datetime`, `bool`, ...) |
| `Sum` / `Min` / `Max` over a JSON path | `int` for whole numbers, else `float` |

`values()` converts model columns the same way objects do: `DateTimeField` values are `datetime` (not text on SQLite), `BooleanField` values are `bool` (not `0` / `1`), `JSONField` values are decoded.

---

## Bulk writes

```python
# Multi-row INSERT in one transaction; accepts objects or dicts
users = await User.bulk_create([{"name": "Ada"}, {"name": "Bob"}], batch_size=500)

# Save the changed columns of many loaded objects with batched UPDATEs
for user in users:
    user.score += 10
await User.bulk_update(users)   # returns how many objects had changes

# UPDATE ... WHERE ...; returns the number of matching rows
await Post.where(Post.author_id == 7).update(published=True)
await Post.where(Post.id == 1).update(views=Post.views + 1)   # atomic increment

# DELETE ... WHERE ...; returns the number of deleted rows
await Session.where(Session.expires_at < now).delete()
```

- `bulk_create()` sets generated primary keys on PostgreSQL and SQLite 3.35+ (older SQLite inserts row by row). MySQL cannot return them, so the objects keep `None`; reload them before calling `save()` or `delete()` on them.
- `bulk_update()` groups objects whose changes touch the same columns: one `executemany` on SQLite and PostgreSQL, `UPDATE ... CASE` statements of up to 200 rows on MySQL. Everything runs in one transaction; if it fails, the objects keep their unsaved changes. Unchanged objects are skipped, an object whose primary key changed is updated on its own, and model hooks do not run. For 1000 rows it is about 7× faster than calling `save()` on each ([BENCHMARK.md](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/BENCHMARK.md)).
- `update()` / `delete()` do not refresh objects already loaded in memory, and cannot be combined with `join()`, `group_by()`, `order_by()`, `limit()` or `offset()`.

---

## Subqueries and raw SQL

```python
# WHERE users.id IN (SELECT orders.user_id FROM orders WHERE orders.total > ?)
big_spenders = Order.query().select(Order.user_id).where(Order.total > 1000)
users = await User.where(User.id.in_(big_spenders)).all()

# Your own SQL, returned as model objects
users = await User.raw("SELECT * FROM users WHERE created_at > ? ORDER BY id", [since])
```

- A query used inside `in_()` becomes a subquery.
- `Model.raw(sql, params)` runs your SQL unchanged and builds objects from the rows. Write `?` placeholders on every database.
- For SQL that does not return model rows, use the engine directly: `engine.fetch_all()`, `engine.execute()` ([Connecting](getting-started.md#run-sql-yourself)).

## Set operations (UNION, INTERSECT, EXCEPT)

```python
paris = User.where(city="Paris")
adults = User.where(User.age >= 18)

users = await paris.union(adults).order_by("name").limit(20).all()   # duplicates removed
users = await paris.union_all(adults).all()                          # duplicates kept
users = await paris.intersect(adults).all()
users = await paris.except_(adults).all()
total = await paris.union(adults).count()
```

- Operators apply strictly **left to right** on every database (`a.union(b).intersect(c)` means `(a UNION b) INTERSECT c`). SQLite and PostgreSQL/MySQL disagree on operator precedence, so the left side is wrapped in a subquery when the operator changes.
- `order_by()` on a compound query takes result column names (`"name"` or `User.name`), not qualified names.
- Members may have their own `order_by()` / `limit()` (e.g. "the 3 newest from each group"); they are wrapped as subqueries automatically.
- Rows hydrate as the first query's model. Use `.values()` for dicts, and compound queries also work as subqueries (`User.id.in_(...)`).
- MySQL supports `INTERSECT` and `EXCEPT` from 8.0.31.
- PostgreSQL: `UNION` / `INTERSECT` / `EXCEPT` (and `DISTINCT`) need comparable columns. Migrations create `JSONField` as `JSONB`, which is comparable. A table with an older `json` column needs `ALTER TABLE t ALTER COLUMN c TYPE jsonb USING c::jsonb`, or use `union_all()`.

## Common table expressions (WITH)

```python
# A named subquery, read like a table. It is aliased as the model's table,
# so model fields keep working in conditions.
adults = User.where(User.age >= 18).cte("adults")
users = await User.query().from_cte(adults).where(User.city == "Paris").all()

# Join a CTE and use its columns via .c
users = await User.query().join(adults, on=adults.c.id == User.id).all()

# As a subquery
users = await User.where(User.id.in_(adults.select("id"))).all()
```

### Recursive CTEs (trees, hierarchies)

```python
# Every category below "electronics", at any depth
root = await Category.where(name="electronics").first()
tree = Category.where(Category.id == root.id).cte("tree", recursive=True)
tree = tree.union_all(Category.query().join(tree, on=Category.parent_id == tree.c.id))

subtree = await Category.query().from_cte(tree).all()
```

`from_cte()` and `join(cte)` add the CTE to the query's `WITH` clause automatically; use `.with_cte(cte)` when a CTE is only referenced elsewhere, such as in a condition.

## JSON paths

Index a `JSONField` to query values inside the JSON document:

```python
attrs = Product.attrs

await Product.where(attrs["color"] == "red").all()
await Product.where(attrs["dims"]["w"] > 100).all()          # nested keys
await Product.where(attrs["tags"][0] == "sale").all()        # array index
await Product.where(attrs["price"].between(10, 50)).all()
await Product.where(attrs["color"].in_(["red", "blue"])).all()
await Product.where(attrs["name"].like("lamp%")).all()
await Product.where(attrs["discount"] == None).all()         # missing key or JSON null

# Select, order, group and aggregate; values() returns decoded Python values
rows = await (
    Product.query()
    .group_by(attrs["color"])
    .order_by(attrs["color"])
    .values(attrs["color"].as_("color"), Count(), Sum(attrs["price"]).as_("total"))
)
```

- Comparisons respect JSON types on every database: numbers compare as numbers (`120.5 > 25`), strings as strings, `True` matches JSON `true`.
- A JSON `null` behaves exactly like SQL `NULL` (and like a missing key) on every database. Comparisons with it are unknown, it groups with missing keys, and it sorts where the database puts NULLs.
- Path keys may contain letters, digits, `_` and `-`; array indexes are non-negative integers.
- `like()` matches the value's text. Plain `like()` is case-insensitive on SQLite but case-sensitive on PostgreSQL and MySQL (JSON text uses a binary collation there); use `ilike()` or `case_sensitive=` for one rule everywhere. `lower()` / `upper()` also apply to the text.
- Compiles to `json_extract` (SQLite), `jsonb #>` (PostgreSQL) and `JSON_EXTRACT` (MySQL). `Sum` / `Avg` / `Min` / `Max` over a JSON path aggregate numbers (PostgreSQL rejects other values).
