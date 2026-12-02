# LunarPhaseORM

**LunarPhaseORM lets your Python program store and find data in SQLite, PostgreSQL and MySQL by working with Python classes and objects, without writing SQL by hand.**

It is *async*: every database call is `await`ed, so it fits modern Python web frameworks such as FastAPI, Litestar and Sanic.

!!! question "What is an ORM?"

    A database keeps data in **tables** made of rows and columns, and you normally talk to it in **SQL**, a separate language. An **ORM** (Object-Relational Mapper) translates for you: a table becomes a Python **class**, a row becomes an **object**, and reading or saving an object becomes the right SQL statement.

---

## A first look

Describe your tables as classes:

```python title="models.py"
--8<-- "docs_src/tutorial/blog/models.py"
```

Then work with them in Python:

```python
--8<-- "docs_src/tutorial/blog/finding_data.py:and"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/finding-data.txt:3:3"
```

LunarPhaseORM turned these lines into two `SELECT` statements and the results back into `Author` and `Post` objects. The [tutorial](tutorial/index.md) builds this example from an empty folder.

---

## Why LunarPhaseORM?

- **Easy to read.** `await Author.create(...)`, `await post.save()`, `Post.where(Post.published == True)`. If you know Laravel's Eloquent or Django's ORM, you will feel at home.
- **No accidental "N+1" queries.** Looping over a list of authors and reading each author's posts runs *one* extra query, not one per author. ([How?](relations-and-batching.md))
- **The same result on every database.** Where SQLite, PostgreSQL and MySQL disagree (letter case, the order of empty values), there is an option that gives one answer everywhere. ([Details](database-differences.md))
- **Migrations written for you.** Change a model, run `lunarphase make:migration`, and the SQL that updates your tables is generated. The commands (`migrate`, `rollback`, `fresh`, `db:seed`) are named like Laravel's.
- **Ready for web apps.** FastAPI, Litestar, Sanic and Starlette integrations give every request its own transaction. ([Web Frameworks](web-frameworks.md))
- **Tested and measured.** The test suite runs on SQLite, PostgreSQL and MySQL, and a benchmark against SQLAlchemy and Tortoise ORM runs on every change ([BENCHMARK.md](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/BENCHMARK.md)).

---

## Where to start

<div class="grid cards" markdown>

-   :material-school:{ .lg .middle } **New to databases or ORMs**

    ---

    Follow the tutorial from the first chapter. It explains every idea in plain words and shows the real output of every step.

    [:octicons-arrow-right-24: Start the tutorial](tutorial/index.md)

-   :material-language-php:{ .lg .middle } **Coming from Laravel**

    ---

    The tutorial has a *Coming from Laravel?* box in every chapter that maps Eloquent and Artisan to LunarPhaseORM.

    [:octicons-arrow-right-24: Tutorial](tutorial/index.md) · [Syntax Cheat Sheet](syntax-cheatsheet.md)

-   :material-language-python:{ .lg .middle } **Coming from Django or SQLAlchemy**

    ---

    Each chapter also compares with Django's ORM and SQLAlchemy, so you can skim the parts you already know.

    [:octicons-arrow-right-24: Tutorial](tutorial/index.md) · [Syntax Cheat Sheet](syntax-cheatsheet.md)

-   :material-book-open-variant:{ .lg .middle } **Looking something up**

    ---

    Every option, method and command, with the exact behaviour on each database.

    [:octicons-arrow-right-24: Guides and reference](getting-started.md)

</div>

---

## Install

```bash
pip install lunarphase-orm                # includes SQLite
pip install "lunarphase-orm[postgres]"    # adds PostgreSQL (asyncpg)
pip install "lunarphase-orm[mysql]"       # adds MySQL (aiomysql)
```

LunarPhaseORM needs Python 3.9 or newer. These docs describe version 0.3.0 and newer; check yours with `pip show lunarphase-orm`.

---

## How these docs are organised

| Section | Use it to | Style |
|---|---|---|
| [Tutorial](tutorial/index.md) | learn, from the first line of code | step by step, one small project |
| [Guides and reference](getting-started.md) | look up a feature or an option | complete, organised by topic |

Every code example in the tutorial, and the output printed below it, is run by the project's test suite, so they always match the current version.

**Need help?** Open an issue on [GitHub](https://github.com/LunarPy-Labs/LunarPhaseORM/issues).
