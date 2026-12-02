# Query Builder API Tutorial

This document details the fluent `QueryBuilder` API, AST query construction, parameter binding, and execution methods.

---

## 1. Query Builder Fluent Syntax

The `QueryBuilder` provides a type-safe, chainable interface for building SQL queries.

Builders are **immutable**: every chained call returns a new builder, so a base query can be reused safely:

```python
adults = User.where(User.age >= 18)
oldest = await adults.order_by("age", "desc").first()  # does not change `adults`
everyone = await adults.all()                            # still all adults
```

Column names, sort directions, join types and `limit`/`offset` values are validated (`ValueError` / `TypeError` on invalid input), so they cannot be used for SQL injection. Values are always sent as bound parameters. The `on` condition of `.join()` is inserted verbatim; never build it from user input.

```python
from lunarphase import Model, PrimaryKeyField, StringField, IntegerField

class User(Model):
    id = PrimaryKeyField()
    name = StringField()
    age = IntegerField()
```

---

## 2. Chainable Clause Syntax

### `.select(*fields: str)`

Specifies columns to retrieve:

```python
# SELECT id, name FROM users;
users = await User.select("id", "name").all()
```

### `.where(*conditions, **kwargs)`

Applies filtering conditions. Supports AST operator expressions and keyword arguments:

```python
# AST Expression Filtering
users = await User.where(User.age >= 18).all()

# Multiple AST Conditions (AND logic)
users = await User.where(User.age >= 18, User.name != "Admin").all()

# Keyword Argument Filtering
users = await User.where(name="Alice", age=25).all()

# IN Expansion via kwarg (__in)
users = await User.where(id__in=[1, 2, 3, 4]).all()

# NULL checks: all three compile to "users.email IS NULL"
users = await User.where(email=None).all()
users = await User.where(User.email == None).all()
users = await User.where(User.email.is_null()).all()
```

An empty `IN` list matches nothing (it compiles to `1 = 0`, which is valid on every dialect).

### `.order_by(field, direction: str = "asc", nulls: str | None = None)`

Sorts results by a column, aggregate, JSON path or expression in `"asc"` or `"desc"` direction:

```python
# ORDER BY age DESC, name ASC
users = await User.where(User.age >= 18).order_by("age", "desc").order_by("name", "asc").all()

# Expressions: case-insensitive name order, a computed value
users = await User.query().order_by(User.name.lower()).all()
items = await Item.query().order_by(Item.price / Item.weight, "desc").all()

# NULLs first or last, the same on every database
users = await User.query().order_by("last_login", "desc", nulls="last").all()
```

Without `nulls`, each database uses its own rule: SQLite and MySQL put NULLs first in ascending order, PostgreSQL puts them last. See [Database Differences](database-differences.md).

### `.limit(count: int)` & `.offset(count: int)`

Controls result set sizing and pagination offset:

```python
# LIMIT 10 OFFSET 20
users = await User.where(User.age >= 18).limit(10).offset(20).all()
```

### `.join(target_model, on, join_type: str = "INNER")`

Performs table joins. `on` is a condition (preferred) or a raw SQL string; `join_type` is `"inner"`, `"left"`, `"right"`, `"full"` or `"cross"`:

```python
# SELECT posts.* FROM posts INNER JOIN users ON posts.user_id = users.id WHERE users.active = ?
posts = await Post.query().join(User, on=Post.user_id == User.id).where(User.active == True).all()
```

### `.with_relations(*relations: str)`

Eagerly loads related models in a single batched query:

```python
# Eagerly loads posts for all fetched authors
authors = await Author.with_relations("posts").all()
```

---

## 3. Query Execution Methods Syntax

| Execution Method | Return Type | Description | Example Syntax |
|---|---|---|---|
| `.all()` | `List[Model]` | Fetches all matching rows as model instances | `users = await User.where(User.age >= 18).all()` |
| `.first()` | `Optional[Model]` | Returns the first matching record or `None` | `user = await User.where(User.name == "Alice").first()` |
| `.count()` | `int` | Executes `SELECT COUNT(*)` query | `total = await User.where(User.age >= 18).count()` |
| `.exists()` | `bool` | Checks if at least 1 record matches condition | `has_alice = await User.where(User.name == "Alice").exists()` |
| `.paginate(page, per_page)` | `Tuple[List[Model], int, int]` | Returns `(items, total_count, total_pages)` | `items, total, pages = await User.query().paginate(page=1, per_page=10)` |
| `.values(*fields)` | `List[dict]` | Returns plain dicts (use for aggregates / grouped queries) | `rows = await User.query().values("id", "name")` |
| `.sum(col)` / `.avg(col)` / `.min(col)` / `.max(col)` | value | One aggregate over the matching rows (`None` if no rows) | `total = await Order.where(status="paid").sum(Order.total)` |
| `.update(**values)` | `int` | `UPDATE` matching rows, returns affected count | `await Post.where(Post.id == 1).update(views=Post.views + 1)` |
| `.delete()` | `int` | `DELETE` matching rows, returns affected count | `await Session.where(Session.expired == True).delete()` |

---

## 4. Comprehensive Pagination Example

```python
async def pagination_tutorial():
    page = 2
    per_page = 10
    
    items, total_count, total_pages = await (
        User.where(User.age >= 18)
        .order_by("id", "asc")
        .paginate(page=page, per_page=per_page)
    )

    print(f"Page {page} of {total_pages} (Total Records: {total_count})")
    for user in items:
        print(f"- [{user.id}] {user.name}")
```

---

## 5. Combining Conditions (OR / NOT)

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

More operators: `not_in([...])`, `not_like("...")`, `between(low, high)`, column-to-column comparisons (`Order.shipped_at > Order.created_at`) and arithmetic (`Order.total * 2 > 100`).

### Text matching and case

```python
User.name.like("ad%")                        # the database's own case rules
User.name.ilike("ad%")                       # case-insensitive on every database
User.name.like("Ad%", case_sensitive=True)   # case-sensitive on every database
User.name.not_ilike("%test%")
User.email.lower() == "ada@example.com"      # case-insensitive equality
User.code.upper().in_(["AB", "CD"])
```

`like()` / `not_like()` without `case_sensitive` follow the database: case-insensitive on SQLite (ASCII letters) and on MySQL's default collations, case-sensitive on PostgreSQL. `ilike()` and `case_sensitive=True/False` give the same result everywhere, and `\` escapes `%` or `_` in them on every database (`ilike("100\\%")`). Compare `lower()` with a lowercase value.

### Arithmetic

`+`, `-`, `*` and `/` work on columns, values and other expressions. `/` is true division on every database (`7 / 2` is `3.5`, as in Python), and dividing by zero gives `NULL` instead of an error.

---

## 6. Aggregates & Grouping

```python
from lunarphase import Count, Sum, Avg, Min, Max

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

`values()` converts model columns the same way instances do: `DateTimeField` values are `datetime` (not text on SQLite), `BooleanField` values are `bool` (not `0` / `1`), `JSONField` values are decoded.

---

## 7. Bulk Writes

```python
# Multi-row INSERT in one transaction; accepts instances or dicts
users = await User.bulk_create([{"name": "Ada"}, {"name": "Bob"}], batch_size=500)

# Save the changed columns of many loaded instances with batched UPDATEs
for user in users:
    user.score += 10
await User.bulk_update(users)   # returns how many instances had changes

# UPDATE ... WHERE ...; returns the number of matching rows
await Post.where(Post.author_id == 7).update(published=True)
await Post.where(Post.id == 1).update(views=Post.views + 1)   # atomic increment

# DELETE ... WHERE ...; returns the number of deleted rows
await Session.where(Session.expires_at < now).delete()
```

- `bulk_create()` sets generated primary keys on PostgreSQL and SQLite 3.35+ (older SQLite inserts row by row). MySQL cannot return them, so the instances keep `None`; reload them before calling `save()` or `delete()` on them.
- `bulk_update()` groups instances whose changes touch the same columns: one `executemany` on SQLite and PostgreSQL, `UPDATE ... CASE` statements of up to 200 rows on MySQL. Everything runs in one transaction; if it fails, the instances keep their unsaved changes. Unchanged instances are skipped, an instance whose primary key changed is updated on its own, and model hooks do not run. For 1000 rows it is about 7× faster than calling `save()` on each (see BENCHMARK.md).
- `update()` / `delete()` do not refresh instances already loaded in memory, and cannot be combined with `join()`, `group_by()`, `order_by()`, `limit()` or `offset()`.

---

## 8. Subqueries & Raw SQL

```python
from lunarphase import Raw

# WHERE users.id IN (SELECT orders.user_id FROM orders WHERE orders.total > ?)
big_spenders = Order.query().select(Order.user_id).where(Order.total > 1000)
users = await User.where(User.id.in_(big_spenders)).all()

# Raw condition: SQL text verbatim, values bound
users = await User.where(Raw("lower(email) = ?", email.lower())).all()

# Raw query hydrated into model instances
users = await User.raw("SELECT * FROM users WHERE created_at > ? ORDER BY id", [since])
```

Raw SQL text is never escaped. Only ever pass values through the parameters, never by formatting them into the string.

---

## 9. Set Operations (UNION / INTERSECT / EXCEPT)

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

---

## 10. Common Table Expressions (WITH)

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

---

## 11. JSON Paths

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

