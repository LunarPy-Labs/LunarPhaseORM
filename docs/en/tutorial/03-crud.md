# 3. Create, read, update, delete

!!! abstract "In this chapter"

    - Add rows to a table
    - Read them back, all at once or one by one
    - Change a row and see exactly which SQL runs
    - Delete a row

These four operations are often called **CRUD**: **C**reate, **R**ead, **U**pdate, **D**elete. Together they cover most of what a program does with its data.

---

## The program

Create `crud.py` in the `blog` folder. The whole file is at the [end of this chapter](#the-whole-program); the sections below explain it piece by piece. Each piece goes inside `async with create_engine(...) as engine:`, like in chapter 1, and uses the models from `models.py`:

```python
import asyncio

from lunarphase import create_engine

from models import Author
```

## Create

```python
--8<-- "docs_src/tutorial/blog/crud.py:create"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/crud.txt:1:3"
```

There are two ways to add a row:

- **`await Author.create(...)`** builds the object and saves it in one step. It returns the saved object, which already knows the `id` the database gave it.
- **`Author(...)` and then `await grace.save()`** builds the object first. Until you save it, it exists only in your program: its `id` is `None`, and the database has no such row. `save()` inserts it and fills in the `id`.

Both send an `INSERT` statement to the database. You pass the columns as keyword arguments: `name=...`, `email=...`.

## Read

```python
--8<-- "docs_src/tutorial/blog/crud.py:read"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/crud.txt:4:8"
```

- **`await Author.all()`** returns every row of the table, as a list of `Author` objects.
- **Printing an object** shows its class and `id`, like `<Author id=1>`. To see the data, use the attributes: `author.name`, `author.email`.
- **`Author.where(condition)`** keeps only the rows that match a condition. **`.first()`** returns the first of them, or **`None`** when no row matches.

The condition `Author.email == "grace@example.com"` looks like a normal comparison, but it is not evaluated in Python. Written with the **class** (`Author.email`, not `author.email`), it builds a description of the condition, which LunarPhaseORM turns into SQL: `WHERE authors.email = ?`. The next chapter shows many more conditions.

!!! warning "Check for `None`"

    `first()` returns `None` when nothing matches. Before using the result, check it:

    ```python
    author = await Author.where(Author.email == email).first()
    if author is None:
        print("No author with that email")
    else:
        print(author.name)
    ```

## Update

```python
--8<-- "docs_src/tutorial/blog/crud.py:update"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/crud.txt:9:11"
```

To change a row, change the object's attribute, then `await obj.save()`.

LunarPhaseORM remembers the values each object had when it was loaded or last saved:

- **`is_dirty`** is `True` when something changed since then;
- **`get_dirty_changes()`** lists what changed.

`save()` uses this to send only the changed columns. To show it, the program switches on **`engine.echo`**, which prints every SQL statement:

```text
[lunarphase.sql] UPDATE authors SET name = ? WHERE id = ?  ('Grace Brewster Hopper', 2)
```

- Only `name` is in the `UPDATE`, because only `name` changed. The email is not sent again.
- The `?` signs are **placeholders**. The values travel separately (the part in brackets), so a value can never be mistaken for SQL. This is what protects you from **SQL injection**, a common security hole.
- The second `save()` printed nothing: nothing had changed, so no SQL ran at all.

!!! tip "See the SQL while you learn"

    Create the engine with `create_engine("sqlite:///blog.db", echo=True)` to print every statement your program sends. It is the quickest way to understand what each line does.

## Delete

```python
--8<-- "docs_src/tutorial/blog/crud.py:delete"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/crud.txt:12:12"
```

- **`await ada.delete()`** removes the row from the database. Because of `on_delete="CASCADE"`, Ada's posts would have been deleted with her; she has none yet.
- **`Author.query()`** starts a query over all rows of the table, and **`.count()`** counts them without loading them.

## The whole program

??? example "crud.py"

    ```python title="crud.py"
    --8<-- "docs_src/tutorial/blog/crud.py"
    ```

Run it:

```bash
python crud.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/crud.txt"
```

## Start again from an empty database

Run `crud.py` a second time and it fails, because `ada@example.com` is already in the table and emails must be unique. While learning, you can empty the database at any time:

```bash
lunarphase fresh --force
```

`fresh` drops **every** table, then runs all migrations again. Use it only on a database whose data you do not need, never on a real application's database. Without `--force` it asks for confirmation first.

## Common mistakes

??? failure "`sqlite3.IntegrityError: UNIQUE constraint failed: authors.email`"

    You tried to create an author whose email is already in the table, for example by running `crud.py` twice. Use another email, or start again with `lunarphase fresh --force`.

??? failure "`AttributeError: 'NoneType' object has no attribute 'name'`"

    `first()` found nothing and returned `None`, and the next line used it as an author. Check for `None` first (see [Read](#read)).

??? failure "I changed an attribute, but the database still has the old value"

    Changing an attribute only changes the object in your program. Call `await obj.save()` to write it to the database.

??? failure "`TypeError` when creating an object"

    A keyword argument is not a field of the model, for example `Author(nam="Ada")`. Check the spelling against `models.py`.

## Coming from another framework?

??? tip "Coming from Laravel?"

    | Eloquent | LunarPhaseORM |
    |---|---|
    | `Author::create(['name' => 'Ada', ...])` | `await Author.create(name="Ada", ...)` |
    | `$author->save()` | `await author.save()` |
    | `Author::all()` | `await Author.all()` |
    | `Author::where('email', $email)->first()` | `await Author.where(email=email).first()` |
    | `$author->isDirty()`, `getDirty()` | `author.is_dirty`, `author.get_dirty_changes()` |
    | `$author->delete()` | `await author.delete()` |
    | `Author::count()` | `await Author.query().count()` |

    There is no `$fillable`: passing a name that is not a field raises `TypeError` instead of being ignored.

??? tip "Coming from Django or SQLAlchemy?"

    - **Django:** `Author.objects.create(...)` is `await Author.create(...)`, and `Author.objects.filter(email=e).first()` is `await Author.where(email=e).first()`. `save()` always sends only the changed columns, as if `update_fields` were computed for you.
    - **SQLAlchemy:** there is no `session.add()` and `session.commit()` for a single object: `await obj.save()` writes it immediately. To group several changes into one transaction, use the Unit of Work or `engine.transaction()` (covered in a later chapter).

---

**Summary:** you created rows with `create()` and `save()`, read them with `all()` and `where(...).first()`, changed one by assigning an attribute and saving, and deleted one with `delete()`. You also saw that only changed columns are sent, with their values kept apart from the SQL.

**Next:** [4. Finding data](04-finding-data.md), where you ask more interesting questions of a bigger blog.
