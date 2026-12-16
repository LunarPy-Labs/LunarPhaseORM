# Models and fields

A model is a Python class that describes one table; its fields are the table's columns, and its objects are rows. This guide covers defining models, every field type and option, foreign keys, indexes, saving and deleting, hooks, soft deletes, base classes, and generating Pydantic schemas.

!!! tip "New to LunarPhaseORM?"

    [Chapter 2](tutorial/02-models-and-migrations.md) of the tutorial introduces models, and [chapter 3](tutorial/03-crud.md) saving and deleting them.

---

## Defining a model

```python
from lunarphase import BooleanField, Model, StringField

class Article(Model):
    title = StringField(nullable=False)
    published = BooleanField(default=False)
```

| In the database | In Python |
|---|---|
| table `articles` | the class `Article` |
| column `title` | the field `title = StringField(...)` |
| one row | one object: `Article(title="Hello")` |

Tables are created and changed by [migrations](migrations-cli.md) generated from your models.

### Table names

The table name is the class name in lower case with an `s` added:

| Class | Table |
|---|---|
| `Article` | `articles` |
| `BlogPost` | `blogposts` |
| `Category` | `categorys` |

Set `__tablename__` whenever the automatic name is not the one you want:

```python
class Category(Model):
    __tablename__ = "categories"
```

### Primary keys

Every row needs a **primary key**, the column that identifies it.

- **Automatic:** a model without a primary key gets `id`, an integer the database assigns (1, 2, 3, ...).
- **Explicit integer:** `id = PrimaryKeyField()` declares the same column yourself. `PrimaryKeyField(auto_increment=False)` makes it an integer you set yourself.
- **Natural key:** any field with `primary_key=True`, such as a code:

    ```python
    class Country(Model):
        code = StringField(primary_key=True)   # "ID", "NL", ...: no automatic id
        name = StringField(nullable=False)

    await Country.create(code="ID", name="Indonesia")
    ```

Subclasses inherit the primary key of their parent.

---

## Field types

```python
from lunarphase import (
    BooleanField, DateTimeField, FloatField, ForeignKeyField,
    IntegerField, JSONField, PrimaryKeyField, StringField,
)
```

| Field | Python value | SQLite | PostgreSQL | MySQL |
|---|---|---|---|---|
| `StringField` | `str`, up to 255 characters | `VARCHAR(255)` | `VARCHAR(255)` | `VARCHAR(255)` |
| `IntegerField` | `int` | `INTEGER` | `INTEGER` | `INTEGER` |
| `FloatField` | `float` | `REAL` | `DOUBLE PRECISION` | `REAL` (8 bytes) |
| `BooleanField` | `bool` | `BOOLEAN` | `BOOLEAN` | `BOOLEAN` |
| `DateTimeField` | `datetime` | ISO-8601 text | `TIMESTAMP` | `DATETIME` |
| `JSONField` | `dict`, `list`, `str`, numbers, `bool`, `None` | `JSON` | `JSONB` | `JSON` |
| `ForeignKeyField` | the referenced row's key | the key's type + `REFERENCES` | same | same |
| `PrimaryKeyField` | `int` | `INTEGER PRIMARY KEY AUTOINCREMENT` | `SERIAL PRIMARY KEY` | `INT AUTO_INCREMENT PRIMARY KEY` |

- Values come back as Python types on every database: `bool` (not `0`/`1`), `datetime` (not text), decoded JSON.
- Assign Python objects to a `JSONField`; they are encoded for you. Do not call `json.dumps()` yourself.
- **Not available yet:** `DecimalField` (money), `UUIDField`, `EnumField`, `DateField`, `TimeField`, a `TextField` without the 255-character limit, and `BinaryField`. They are planned. Until then, store money as an integer number of cents.

!!! warning "Time zones"

    Store `DateTimeField` values as naive UTC datetimes (`datetime.now(timezone.utc).replace(tzinfo=None)`). Values with a time zone are stored as they are, so mixing them with naive values, or with other offsets, sorts and compares wrongly on SQLite.

## Field options

Every field except `PrimaryKeyField` accepts:

| Option | Default | Meaning |
|---|---|---|
| `nullable` | `True` | `False` makes a value required (`NOT NULL`). |
| `default` | `None` | Used when no value is given. A function is called for each new object (`default=make_code`, without parentheses), and `[]` or `{}` are copied, never shared. |
| `unique` | `False` | No two rows may have the same value ([indexes](#indexes-and-unique-columns)). Not on `JSONField`. |
| `index` | `False` | Creates an index, for faster lookups by this column. Not on `JSONField`. |
| `primary_key` | `False` | Makes the field the primary key ([above](#primary-keys)). Not on `JSONField` or `ForeignKeyField`. |

`ForeignKeyField` adds `target` and `on_delete` ([below](#foreign-keys-foreignkeyfield)).

---

## Foreign keys (`ForeignKeyField`)

`ForeignKeyField` is a column holding another model's primary key. Migrations create a `FOREIGN KEY` constraint for it, so the database itself keeps the data consistent:

```python
class Author(Model):
    name = StringField(nullable=False)
    posts = HasMany(lambda: Post)                  # foreign_key= found automatically

class Post(Model):
    author_id = ForeignKeyField(Author, on_delete="CASCADE", nullable=False)
    author = BelongsTo(Author)                     # uses author_id

class Comment(Model):
    post_id = ForeignKeyField(lambda: Post, on_delete="CASCADE", nullable=False)   # lambda: defined later

class Profile(Model):
    author_id = ForeignKeyField(Author, on_delete="SET NULL")    # nullable by default
```

| `on_delete` | When the referenced row is deleted |
|---|---|
| `"RESTRICT"` (default) | the delete fails while rows still reference it |
| `"CASCADE"` | the referencing rows are deleted too (and their own `CASCADE` children) |
| `"SET NULL"` | the column is set to `NULL`; needs `nullable=True` |
| `"NO ACTION"` | like `RESTRICT`, checked at the end of the statement |

- Inserting or updating a row that points at a missing parent fails with the driver's integrity error, on every database. SQLite enforces foreign keys because LunarPhaseORM enables `PRAGMA foreign_keys` on its connections.
- The column type follows the target's primary key (`INTEGER` for an automatic `id`, `VARCHAR(255)` for a `StringField` key).
- `ON DELETE` runs in the database. Objects already loaded in memory are not updated, and neither are their cached relations: query again to see the result.
- Relations (`BelongsTo`, `HasMany`, `HasOne`) use the `ForeignKeyField` that points at the related model when `foreign_key=` is omitted. If a model has several foreign keys to the same model (`sender_id`, `recipient_id`), pass `foreign_key=`.
- A plain `IntegerField` still works with relations (`foreign_key="author_id"`), without a constraint.
- `ForeignKeyField(..., unique=True)` makes a one-to-one relation.

See [Relations](relations-and-batching.md) for using them, and [Migrations](migrations-cli.md#foreign-keys-in-migrations) for how the constraints are created and changed.

## Indexes and unique columns

Every field except `PrimaryKeyField` and `JSONField` accepts `unique=True` (a `UNIQUE` index) and `index=True` (a plain index). Indexes over several columns go in `__indexes__`:

```python
from lunarphase import Index

class Person(Model):
    __tablename__ = "people"
    email = StringField(unique=True)            # uq_people_email
    tenant_id = IntegerField(index=True)        # ix_people_tenant_id
    last_name = StringField()
    first_name = StringField()

    __indexes__ = [
        Index("last_name", "first_name"),                       # ix_people_last_name_first_name
        Index("tenant_id", "email", unique=True),               # unique per tenant
        Index("tenant_id", "last_name", name="people_by_name"),  # your own name
    ]
```

- Migrations create them with `CREATE [UNIQUE] INDEX`, and add, drop or recreate them when the model changes. This works on existing tables too, SQLite included.
- Default names are `ix_<table>_<columns>` and `uq_<table>_<columns>`, shortened with a hash past 60 characters. Migrations only manage indexes with these prefixes or a name declared in the model, so indexes you create yourself are left alone.
- Inserting a duplicate into a unique index fails with the driver's integrity error. `NULL` values never collide, so several rows may have `email = NULL`.
- JSON columns cannot be indexed the same way on every database (MySQL refuses), so they are rejected when the model is defined.

---

## Creating, saving and deleting

| Call | Does | SQL |
|---|---|---|
| `await Article.create(title="Hi")` | builds and saves an object, returns it with its `id` | `INSERT` |
| `article = Article(title="Hi")` | builds an object in memory only; unknown names raise `TypeError` | none |
| `await article.save()` | inserts a new object, or updates the changed columns of a loaded one | `INSERT` or `UPDATE`, or nothing |
| `await article.delete()` | deletes the row (soft-deletes it on [`SoftDeletes`](#soft-deletes) models) | `DELETE` |

```python
article = Article(title="Draft")
await article.save()          # INSERT; article.id is set

article.title = "Final"
await article.save()          # UPDATE articles SET title = ? WHERE id = ?
await article.save()          # nothing changed: no SQL

await article.delete()        # DELETE FROM articles WHERE id = ?
```

- `save()` and `delete()` return whether any SQL ran.
- A row whose primary key you set yourself is inserted too: `await Country.create(code="ID", ...)`. After `delete()`, `save()` inserts the row again.
- `save()` and `delete()` accept `engine=` to use an engine other than the default.

### Tracking changes

Each object remembers its values from when it was loaded or last saved, and `save()` sends only what changed:

```python
article.title = "New title"
article.is_dirty              # True
article.get_dirty_changes()   # {'title': 'New title'}
article.discard_changes()     # back to the loaded values; is_dirty is False again
```

Changes inside `JSONField` values (`article.meta["key"] = 1`) and changes of type (`26` to `"26"`) count too.

### Many rows at once

`Model.bulk_create()`, `Model.bulk_update()`, and `update()` / `delete()` on a query write many rows in a few statements. See [Bulk writes](query-builder.md#bulk-writes).

### From a dictionary

`Article.hydrate({"id": 10, "title": "Hello"})` builds an object from a row you already have, as if it had been loaded, without running SQL.

---

## Lifecycle hooks

Define any of these methods on a model to run code around its writes. They take no arguments and may be plain or `async`:

| Hook | Runs |
|---|---|
| `before_save` / `after_save` | around every `save()` and `create()`: inserts and updates |
| `before_create` / `after_create` | around the `INSERT` (inside the save hooks) |
| `before_update` / `after_update` | around the `UPDATE` of a changed row (inside the save hooks) |
| `before_delete` / `after_delete` | around `delete()`, including soft deletes and `force_delete()` |
| `before_restore` / `after_restore` | around `restore()` of a soft-deleted row |

```python
from datetime import datetime, timezone

class Article(Model):
    title = StringField(nullable=False)
    slug = StringField()
    updated_at = DateTimeField()

    def before_save(self):
        self.slug = slugify(self.title)  # values set here are written with the row
        self.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

    async def after_create(self):
        await AuditLog.create(action="created", article_id=self.id)

    def before_delete(self):
        if self.title == "Home":
            raise PermissionError("the home page cannot be deleted")  # stops the delete
```

- The order on insert is `before_save`, `before_create`, `INSERT`, `after_create`, `after_save`, and on update `before_save`, `before_update`, `UPDATE`, `after_update`, `after_save`.
- `save()` on an unchanged object runs `before_save` only. If that hook changes a field, the change is written and the update hooks run.
- **An exception in a hook stops the operation.** When a model defines an `after_*` hook, the write and its hooks run in one transaction (a savepoint inside an existing transaction), so an exception in `after_create` also rolls the `INSERT` back and leaves the object as it was before `save()`. Models with only `before_*` hooks need no transaction.
- `UnitOfWork.commit()` runs the hooks of every object it writes inside its own transaction.
- `bulk_create()`, `bulk_update()`, `query.update()` and `query.delete()` run no hooks.

## Soft deletes

Inherit from `SoftDeletes` instead of `Model` to keep deleted rows, like Laravel's `SoftDeletes`. The model gets a nullable `deleted_at` column (`DateTimeField`), created last by migrations:

```python
from lunarphase import SoftDeletes

class Post(SoftDeletes):
    title = StringField(nullable=False)

await post.delete()                  # UPDATE posts SET deleted_at = <now, UTC> WHERE id = ?
post.trashed                         # True
await Post.all()                     # leaves deleted rows out: ... WHERE posts.deleted_at IS NULL
await Post.with_trashed().all()      # every row
await Post.only_trashed().count()    # deleted rows only
await post.restore()                 # deleted_at = NULL again
await post.force_delete()            # DELETE FROM posts WHERE id = ?
```

- Every query of the model leaves deleted rows out: `all()`, `first()`, `count()`, `exists()`, aggregates, `values()`, `paginate()`, subqueries and relations. `with_trashed()` and `only_trashed()` work on any query: `Post.where(...).with_trashed()`. The condition is added with `AND` after your conditions (so `or_where()` cannot reach deleted rows) and names the table, so joins with other soft-deleting tables work.
- `query.delete()` soft-deletes the matching rows, `query.force_delete()` removes them, and `query.restore()` restores the matching deleted rows. `query.update()` changes rows that are not deleted, unless `with_trashed()` is used.
- `delete()` and `restore()` write only `deleted_at`; other unsaved changes stay unsaved. `deleted_at` is the current UTC time without time zone or microseconds.
- A `HasMany` relation to a soft-deleting model skips its deleted rows, and a `BelongsTo` relation to a deleted row is `None`.
- `Model.raw()` runs your SQL unchanged, and a query over a CTE (`from_cte()`) reads the rows the CTE's own query selected.
- A unique index also covers deleted rows, so a new row cannot reuse the value of a deleted one.
- To index the column, redefine it: `deleted_at = DateTimeField(index=True)`.

## Abstract base models

A base class with `__abstract__ = True` has no table; its fields are copied to every subclass. An abstract base gets no automatic `id`, so a subclass can declare its own primary key:

```python
class Timestamped(Model):
    __abstract__ = True
    created_at = DateTimeField()

class Tag(Timestamped):
    code = StringField(primary_key=True)  # the only primary key
```

## Conditions

Fields used on the **class** build conditions for queries: `Article.title == "Hi"`, `Article.views >= 50`, `Article.title.ilike("%orm%")`, `Article.id.in_([1, 2])`. They do not compare anything in Python; they describe a `WHERE` clause. Every operator is listed in [Querying](query-builder.md#filtering).

---

## Pydantic schemas (`to_pydantic()`)

Generate Pydantic v2 models from a model's fields for API request and response bodies. Install the extra first: `pip install "lunarphase-orm[pydantic]"` (the `fastapi` extra includes it).

```python
class Author(Model):
    name = StringField(nullable=False)
    email = StringField()
    age = IntegerField(default=18)
    tags = JSONField(default=[])

AuthorOut = Author.to_pydantic()               # "read": every field, for responses
AuthorIn = Author.to_pydantic("create")        # request body for creating; no auto-increment id
AuthorPatch = Author.to_pydantic("update")     # request body for partial updates

# Create from a validated body
body = AuthorIn.model_validate({"name": "Ada", "tags": ["admin"]})
author = await Author.create(**body.model_dump())

# Responses validate model objects directly (from_attributes)
out = AuthorOut.model_validate(author)
print(out.model_dump_json())

# Partial update: only the fields the client sent
patch = AuthorPatch.model_validate({"email": "ada@example.com"})
for key, value in patch.model_dump(exclude_unset=True).items():
    setattr(author, key, value)
await author.save()
```

| Mode | Fields | Use |
|---|---|---|
| `"read"` (default) | every field; the primary key is required | responses, `response_model` in FastAPI |
| `"create"` | an auto-increment primary key is left out; a natural key (`StringField(primary_key=True)`) stays required | request bodies that create rows |
| `"update"` | primary keys left out; every field may be omitted; `null` only for nullable fields | PATCH bodies, with `model_dump(exclude_unset=True)` |

- Types: `IntegerField` / `PrimaryKeyField` → `int`, `StringField` → `str`, `FloatField` → `float`, `BooleanField` → `bool`, `DateTimeField` → `datetime`, `JSONField` → any JSON value. Nullable fields are `Optional`.
- Defaults carry over. Callable and container defaults (`default=[]`) produce a fresh value for every validation, as for model objects.
- `StringField` columns are `VARCHAR(255)`, so the schema rejects longer strings, which MySQL and PostgreSQL would also reject.
- `include=` / `exclude=` select fields: `Author.to_pydantic(name="AuthorPublic", include=["id", "name"])`. Pass `name=` when you create more than one schema per mode, so the names in your OpenAPI document stay unique. The default names are `Author`, `AuthorCreate` and `AuthorUpdate`.
- Relations (`HasMany`, `BelongsTo`, ...) are not included.
- On `SoftDeletes` models, `deleted_at` appears only in `"read"` schemas unless you name it in `include=`, so clients cannot delete or restore rows by sending it.
- Calling `to_pydantic()` again with the same arguments returns the same class.
