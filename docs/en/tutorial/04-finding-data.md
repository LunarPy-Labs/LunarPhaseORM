# 4. Finding data

!!! abstract "In this chapter"

    - Filter rows with conditions
    - Combine conditions with AND and OR
    - Sort, limit and count results
    - Split results into pages
    - Build a query step by step and reuse it

---

## Sample data

Questions are more interesting with more data. Start from an empty database:

```bash
lunarphase fresh --force
```

```text title="Output"
--8<-- "docs_src/tutorial/output/fresh.txt"
```

Then create `sample_data.py`. It adds three authors and six posts, using only what you learned in the previous chapter:

```python title="sample_data.py"
--8<-- "docs_src/tutorial/blog/sample_data.py"
```

- Notice `author_id=ada.id`: a post is linked to its author by storing the author's `id` in the foreign key column.
- `add_sample_data()` is a normal async function, so other programs can import and call it.
- The last lines make the file runnable on its own as well: `python sample_data.py` fills an empty database. The line `if __name__ == "__main__":` is true only when you run the file directly, not when another file imports it.

The program of this chapter, `finding_data.py`, calls `add_sample_data()` first, then asks its questions. The whole file is at the [end of this chapter](#the-whole-program).

## Filter with `where()`

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:where"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:1:2"
```

`where()` accepts conditions in two styles. Both produce the same SQL, `WHERE posts.published = ?`:

- **An expression**, written with the class: `Post.published == True`. It works with every comparison operator.
- **A keyword**, `published=False`: shorter, and only for "equals".

`[post.title for post in published]` is a normal Python list comprehension: it collects the title of each post.

!!! note "Why `== True` and not `is True`?"

    LunarPhaseORM can give `==` a new meaning on `Post.published`, but Python never lets anyone change `is`. `Post.published is True` is simply `False`, and `where()` rejects it. Code checkers such as flake8 may warn about `== True`; use the keyword style, `where(published=True)`, if you prefer.

## Several conditions: AND

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:and"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:3:3"
```

Separate conditions with commas, and a row must match **all** of them. Here: posts written by Grace **and** published.

## Either condition: OR

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:or"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:4:4"
```

- **`or_(a, b)`** matches rows where **at least one** condition is true. Import it with `from lunarphase import or_`. (`and_` and `not_` exist too.)
- **`ilike("%bug%")`** matches text against a **pattern**. `%` stands for "any text, or none", so `%bug%` means "contains *bug*". The `i` stands for *insensitive*: upper and lower case are treated alike, so it also finds "Bug".

!!! info "`ilike()` or `like()`?"

    `like()` follows each database's own rules: SQLite ignores letter case, PostgreSQL does not. `ilike()` ignores case on every database, so it gives the same answer everywhere. See [Database Differences](../database-differences.md) for more.

## More operators

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:operators"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:5:7"
```

The sample posts have no `body`, so all six match `is_null()`. The operators you can use in conditions:

| Write | Means | SQL |
|---|---|---|
| `Post.id == 1` | equal to | `=` |
| `Post.id != 1` | not equal to | `!=` |
| `Post.id < 3`, `Post.id <= 3` | less than (or equal) | `<`, `<=` |
| `Post.id > 3`, `Post.id >= 3` | greater than (or equal) | `>`, `>=` |
| `Post.id.between(2, 4)` | from 2 to 4, both included | `BETWEEN` |
| `Author.name.in_(["Ada", "Grace"])` | one of the values in the list | `IN (...)` |
| `Author.name.not_in([...])` | none of the values | `NOT IN (...)` |
| `Post.title.ilike("%git%")` | matches the pattern, ignoring case | `LIKE` / `ILIKE` |
| `Post.body.is_null()` | has no value | `IS NULL` |
| `Post.body.is_not_null()` | has a value | `IS NOT NULL` |

`Post.body == None` also works and becomes `IS NULL`.

## Sort and limit

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:order"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:8:9"
```

- **`order_by("title")`** sorts by title, A to Z. Add `"desc"` to reverse the order: `order_by("id", "desc")` puts the highest `id`, the newest post, first.
- **`limit(3)`** keeps at most three rows.
- **`first()`** after `order_by()` gives you "the newest", "the cheapest", and so on.

Without `order_by()`, the database returns rows in whatever order is convenient for it. Always sort when the order matters.

## Count and check

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:count"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:10:11"
```

- **`count()`** returns how many rows match.
- **`exists()`** returns `True` if at least one row matches.

Both ask the database for the answer without loading the rows, which is much faster than `len(await ....all())` on a big table.

## Pages

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:paginate"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:12:12"
```

Lists on websites are usually split into pages. `paginate(page=2, per_page=4)` returns three things at once:

- the rows of that page (here, posts 5 and 6);
- the total number of matching rows (6);
- the number of pages (2).

Pages are numbered from 1. Sort the query first, so every row appears on exactly one page.

## Build a query step by step

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:reuse"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:13:14"
```

A query is an object you can keep in a variable:

- **`Post.where(...)`**, **`Post.query()`**, `order_by()`, `limit()` and the others build a query. Nothing is sent to the database yet.
- Each of them returns a **new** query, so `published` is unchanged after `published.order_by(...)` and can be reused.
- The query runs when you `await` one of **`all()`**, **`first()`**, **`count()`**, **`exists()`** or **`paginate()`**.

This lets you build a query in several steps, for example adding a filter only when a search box was filled in.

## The whole program

??? example "finding_data.py"

    ```python title="finding_data.py"
    --8<-- "docs_src/tutorial/blog/finding_data.py"
    ```

```bash
python finding_data.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt"
```

To run it again, start with `lunarphase fresh --force`, because the sample data can only be added once.

## Common mistakes

??? failure "`TypeError: Expected a condition such as User.age > 18, got False`"

    The condition was evaluated by Python before `where()` saw it, so `where()` received a plain `True` or `False`. This happens with `is` (`Post.published is True`) and with conditions written on an object instead of the class (`post.published == True`). Write conditions with the class and `==`: `Post.published == True`.

??? failure "A pattern search finds nothing"

    `ilike("bug")` without `%` only matches the exact text "bug". Use `%bug%` for "contains", `bug%` for "starts with" and `%bug` for "ends with".

??? failure "Results come back in a different order each time"

    Add `order_by()`. Without it, the order is up to the database.

## Coming from another framework?

??? tip "Coming from Laravel?"

    | Eloquent | LunarPhaseORM |
    |---|---|
    | `Post::where('published', true)->get()` | `await Post.where(published=True).all()` |
    | `->where('id', '<=', 2)` | `.where(Post.id <= 2)` |
    | `->orWhere(...)` | `or_(...)`, or `.or_where(...)` |
    | `->whereIn('name', [...])` | `.where(Author.name.in_([...]))` |
    | `->whereNull('body')` | `.where(Post.body.is_null())` |
    | `->orderBy('title')`, `->latest('id')` | `.order_by("title")`, `.order_by("id", "desc")` |
    | `->take(3)` | `.limit(3)` |
    | `->count()`, `->exists()` | `await ....count()`, `await ....exists()` |
    | `->paginate(4)` | `await ....paginate(page=2, per_page=4)`, which returns `(items, total, pages)` |

??? tip "Coming from Django or SQLAlchemy?"

    - **Django:** `filter(published=True)` is `where(published=True)`; `Q(a) | Q(b)` is `or_(a, b)`; `title__icontains="bug"` is `Post.title.ilike("%bug%")`; `order_by("-id")` is `order_by("id", "desc")`; slicing `[:3]` is `limit(3)`. Like a `QuerySet`, a query is lazy and runs when awaited.
    - **SQLAlchemy:** conditions are written the same way (`Post.id <= 2`, `or_(...)`, `in_()`, `is_(None)` is `is_null()`), but you call methods on the model instead of passing `select(Post)` to a session, and results are model objects directly, without `.scalars()`.

---

**Summary:** you filtered with `where()`, combined conditions with commas (AND) and `or_()` (OR), used comparison and pattern operators, sorted with `order_by()`, limited with `limit()`, counted with `count()` and `exists()`, paginated with `paginate()`, and reused a query.

**Next:** [5. Relations between tables](05-relations.md), where posts and authors get connected as objects. For every query option, see the [Query Builder](../query-builder.md) reference.
