# 2. Models and migrations

!!! abstract "In this chapter"

    - What a model is
    - Describe the blog's two tables, authors and posts, as Python classes
    - What a migration is
    - Create the tables with the `lunarphase` command

---

## What is a model?

A database keeps data in **tables**. A table looks like a spreadsheet: every **column** has a name and a type of value, and every **row** is one record. The blog's authors could look like this:

| id | name | email |
|---|---|---|
| 1 | Ada Lovelace | ada@example.com |
| 2 | Grace Hopper | grace@example.com |

A **model** is a Python class that describes one table. Each part of the table has a Python counterpart:

| In the database | In Python |
|---|---|
| the table `authors` | the class `Author` |
| the column `name` | the attribute `name = StringField()` |
| one row | one object, e.g. `Author(name="Ada Lovelace", ...)` |

## Write the models

Create `models.py` in the `blog` folder:

```python title="models.py"
--8<-- "docs_src/tutorial/models/02.py"
```

Here is what each part means.

`class Author(Model):`
:   Inheriting from `Model` turns a class into a model. The table name is the class name in lower case with an `s` added: `Author` becomes `authors`, `Post` becomes `posts`. To choose another name, add `__tablename__ = "writers"` to the class. Do that whenever the automatic name reads badly: `Category` would become `categorys`, and `BlogPost` would become `blogposts`.

`id`, which you did not write
:   Every model gets an `id` column automatically. It is the **primary key**: a number the database gives each new row (1, 2, 3, ...) and never reuses, so every row can be found by it.

`name = StringField(nullable=False)`
:   A text column (up to 255 characters). `nullable=False` makes it required: a row without a name is refused. In databases, a missing value is called `NULL`, hence the name *nullable*.

`email = StringField(nullable=False, unique=True)`
:   `unique=True` means no two authors may have the same email. The database checks this for you.

`published = BooleanField(default=False)`
:   A true/false column. `default=False` is used when you create a post without saying whether it is published.

`author_id = ForeignKeyField(Author, on_delete="CASCADE", nullable=False)`
:   Links each post to its author by storing the author's `id`. This is called a **foreign key**.

    - The database refuses an `author_id` that does not belong to an existing author.
    - `on_delete="CASCADE"`: when an author is deleted, their posts are deleted too.

The field types used in this tutorial:

| Field | Python value | Example |
|---|---|---|
| `StringField` | `str` | `"Ada Lovelace"` |
| `IntegerField` | `int` | `42` |
| `FloatField` | `float` | `9.5` |
| `BooleanField` | `bool` | `True` |
| `DateTimeField` | `datetime` | `datetime(2026, 12, 2, 9, 30)` |
| `JSONField` | `dict`, `list`, ... | `{"tags": ["python"]}` |
| `ForeignKeyField` | the other row's `id` | `1` |

All the options are in [Models and fields](../models-and-fields.md).

## What is a migration?

Your models describe the tables you **want**. The database does not know about them yet: `blog.db` is still empty.

A **migration** is a small Python file containing the SQL that changes the database's structure. It has two parts:

- `upgrade()` applies the change, for example creating a table;
- `downgrade()` undoes it.

Migration files are kept in your project, next to your code. Every copy of the application (yours, a teammate's, the production server) runs the same files in the same order, so all of them end up with the same tables. Think of them as commits for the structure of your database.

You do not write migrations by hand. LunarPhaseORM compares your models with the database and writes the migration for you.

## Tell the `lunarphase` command where things are

Installing LunarPhaseORM also installed the `lunarphase` command. It needs two settings:

- **the database URL**: the same one you used in `hello.py`;
- **the module that defines your models**: `models`, for `models.py`.

Set them once in your terminal:

=== "macOS / Linux"

    ```bash
    export LUNARPHASE_DATABASE_URL=sqlite:///blog.db
    export LUNARPHASE_MODELS=models
    ```

=== "Windows (PowerShell)"

    ```powershell
    $env:LUNARPHASE_DATABASE_URL = "sqlite:///blog.db"
    $env:LUNARPHASE_MODELS = "models"
    ```

These settings last until you close the terminal. In a new terminal, set them again, or pass them to each command as `--database-url sqlite:///blog.db --models models`.

## Check the status

```bash
lunarphase status
```

```text title="Output"
--8<-- "docs_src/tutorial/output/status-empty.txt"
```

There are no migrations yet.

## Generate the migration

```bash
lunarphase make:migration create_blog_tables
```

```text title="Output"
--8<-- "docs_src/tutorial/output/make-migration.txt"
```

- `create_blog_tables` is a name you choose; describe the change.
- The number in front is the time the file was created, so migrations always run in the order they were made. Yours will be a different number.

Open the new file in the `migrations` folder:

```python title="migrations/1796199783_create_blog_tables.py"
--8<-- "docs_src/tutorial/output/migration-file.py.txt"
```

- `upgrade()` creates both tables and the index that keeps emails unique.
- `downgrade()` removes the tables again, in reverse order: posts first, because they point to authors.
- `SQLITE_REBUILT_TABLES` is used when a later change forces SQLite to rebuild a table. You can ignore it.

!!! warning "Always read a migration before running it"

    When you remove a field from a model, the generated migration drops that column, together with its data.

## Run the migration

```bash
lunarphase migrate
```

```text title="Output"
--8<-- "docs_src/tutorial/output/migrate.txt"
```

Check again:

```bash
lunarphase status
```

```text title="Output"
--8<-- "docs_src/tutorial/output/status-applied.txt"
```

`[X]` marks a migration that has run. A **batch** is everything one `lunarphase migrate` applied; `lunarphase rollback` undoes the last batch.

Your project now looks like this:

```text
blog/
├── .venv/
├── blog.db                  the database
├── hello.py
├── migrations/
│   └── 1796199783_create_blog_tables.py
└── models.py
```

!!! info "LunarPhaseORM keeps track of what has run"

    `migrate` records each migration in a table of its own, `_lunarphase_migrations`, and only runs the files that are not recorded there yet. Running `lunarphase migrate` again does nothing until you add a new migration.

## Common mistakes

??? failure "`error: ModuleNotFoundError: No module named 'models'`"

    The command could not import your models. Either you ran it in another folder (`cd` into `blog`, where `models.py` is), or `LUNARPHASE_MODELS` names another module.

??? failure "`sqlite3.OperationalError: no such table: authors`"

    A program used a table that does not exist yet. Run `lunarphase migrate` first, and check that the program and the command use the same database URL (`sqlite:///blog.db`).

??? failure "I changed a model, but the table did not change"

    Models are not applied automatically. After changing a model, run `lunarphase make:migration` with a new name, read the file, then run `lunarphase migrate`. Do not edit a migration that has already run; make a new one instead.

## Coming from another framework?

??? tip "Coming from Laravel?"

    - In Laravel you write each migration by hand with the `Schema` builder. Here the migration is generated from the models, so the model is the single place where columns are declared.
    - The commands have the same names as Artisan's: `migrate`, `rollback`, `reset`, `refresh`, `fresh` and `migrate:status`. `migrate:rollback`, `migrate:fresh` and the other `migrate:` names work as aliases.
    - Table names are simpler than Eloquent's: the class name in lower case plus `s` (`BlogPost` becomes `blogposts`, `Category` becomes `categorys`), not `blog_posts` and `categories`. Set `__tablename__` to get Eloquent's names.

??? tip "Coming from Django or SQLAlchemy?"

    - **Django:** `make:migration` is `makemigrations` and `migrate` is `migrate`. The generated file contains SQL instead of operations, so you can see exactly what will run.
    - **SQLAlchemy:** this is like Alembic's `--autogenerate`, built in. The model classes double as the table definitions; there is no separate `Table` or `metadata` object.

---

**Summary:** you described two tables as models, generated a migration from them and ran it. `blog.db` now has empty `authors` and `posts` tables.

**Next:** [3. Create, read, update, delete](03-crud.md), where you fill them.
