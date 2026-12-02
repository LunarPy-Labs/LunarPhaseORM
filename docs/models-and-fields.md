# Models & Fields Tutorial

This document details model definition mechanics, field descriptor configurations, active record methods, and AST operator overloading syntax.

---

## 1. Model Definition (`lunarphase.Model`)

Models represent database tables. To create a model, inherit from `lunarphase.Model`:

```python
from lunarphase import Model, PrimaryKeyField, StringField, IntegerField

class Article(Model):
    __tablename__ = "articles"  # Explicit table name specification

    id = PrimaryKeyField()
    title = StringField(nullable=False)
    views = IntegerField(default=0)
```

### Table Name Resolution Rules

1. **Explicit Specification**: Set `__tablename__ = "custom_table_name"`.
2. **Automatic Default**: If `__tablename__` is omitted, the metaclass (`ModelBase`) automatically converts the class name to lowercase plural (e.g. `User` -> `"users"`).

---

## 2. Field Descriptors Syntax Reference

Field descriptors define column data types, constraints, and defaults.

```python
from lunarphase import (
    PrimaryKeyField,
    StringField,
    IntegerField,
    FloatField,
    BooleanField,
    DateTimeField,
    JSONField,
    ForeignKeyField,
    Index,
)
```

### Field Type Options & Constructor Reference

| Field Descriptor | Parameters | SQL Data Type | Usage Example |
|---|---|---|---|
| `PrimaryKeyField` | `name=None`, `auto_increment=True` | `INTEGER PRIMARY KEY AUTOINCREMENT` | `id = PrimaryKeyField()` |
| `StringField` | `name=None`, `nullable=True`, `default=None` | `VARCHAR(255)` | `title = StringField(nullable=False)` |
| `IntegerField` | `name=None`, `nullable=True`, `default=None` | `INTEGER` | `views = IntegerField(default=0)` |
| `FloatField` | `name=None`, `nullable=True`, `default=None` | `REAL` (PostgreSQL: `DOUBLE PRECISION`) | `price = FloatField(default=0.0)` |
| `BooleanField` | `name=None`, `nullable=True`, `default=None` | `BOOLEAN` | `is_published = BooleanField(default=False)` |
| `DateTimeField` | `name=None`, `nullable=True`, `default=None` | `DATETIME` (PostgreSQL: `TIMESTAMP`) | `created_at = DateTimeField()` |
| `JSONField` | `name=None`, `nullable=True`, `default=None` | `JSON` (PostgreSQL: `JSONB`) | `tags = JSONField(default=[])` |
| `ForeignKeyField` | `target`, `on_delete="RESTRICT"`, `nullable=True`, `default=None` | the target key's type + `FOREIGN KEY` | `author_id = ForeignKeyField(Author, on_delete="CASCADE")` |

### Foreign Keys (`ForeignKeyField`)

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
- The column type follows the target's primary key (`INTEGER` for `PrimaryKeyField`, `VARCHAR(255)` for a `StringField` key).
- `ON DELETE` runs in the database. Instances already loaded in memory are not updated, and neither are their cached relations: query again to see the result.
- Relations (`BelongsTo`, `HasMany`, `HasOne`) use the `ForeignKeyField` that points at the related model when `foreign_key=` is omitted. If a model has several foreign keys to the same model (`sender_id`, `recipient_id`), pass `foreign_key=`.
- A plain `IntegerField` still works with relations (`foreign_key="author_id"`), without a constraint.

See [Migrations](migrations-cli.md#3-foreign-keys-in-migrations) for how the constraints are created and changed.

### Indexes and Unique Columns

Every field except `PrimaryKeyField` and `JSONField` accepts `unique=True` (a `UNIQUE` index) and `index=True` (a plain index). Indexes over several columns go in `__indexes__`:

```python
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
- `ForeignKeyField(..., unique=True)` makes a one-to-one relation.
- JSON columns cannot be indexed the same way on every database (MySQL refuses), so they are rejected when the model is defined.

---

## 3. Active Record Methods Tutorial

Every model instance inherits essential active record methods:

### `.create(**kwargs) -> Model`

Instantiates and saves a model record in a single operation:

```python
article = await Article.create(title="LunarPhaseORM Release", views=100)
```

### `.save() -> bool`

Persists changes to the database. Compares the current attributes with the snapshot taken when the instance was loaded or last saved, and updates only the changed columns:

```python
article = Article(title="Draft Article", views=0)
await article.save()  # Executes INSERT

article.views = 5  # Mark field as dirty
await article.save()  # Executes UPDATE articles SET views = 5 WHERE id = 1;
```

### `.delete() -> bool`

Deletes the model instance from the database:

```python
article = await Article.where(id=1).first()
await article.delete()  # Executes DELETE FROM articles WHERE id = 1;
```

### `.hydrate(row: dict) -> Model`

Hydrates a dictionary row into a tracked model instance without triggering database SQL:

```python
raw_row = {"id": 10, "title": "Hydrated Article", "views": 500}
article = Article.hydrate(raw_row)
print(article.title)  # "Hydrated Article"
```

### Lifecycle Hooks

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
- `save()` on an unchanged instance runs `before_save` only. If that hook changes a field, the change is written and the update hooks run.
- **An exception in a hook stops the operation.** When a model defines an `after_*` hook, the write and its hooks run in one transaction (a savepoint inside an existing transaction), so an exception in `after_create` also rolls the `INSERT` back and leaves the instance as it was before `save()`. Models with only `before_*` hooks need no transaction.
- `UnitOfWork.commit()` runs the hooks of every object it writes inside its own transaction.
- `bulk_create()`, `query.update()` and `query.delete()` do not load instances and run no hooks.

### Soft Deletes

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

### Abstract Base Models

A base class with `__abstract__ = True` has no table; its fields are copied to every subclass. An abstract base gets no automatic `id`, so a subclass can declare its own primary key:

```python
class Timestamped(Model):
    __abstract__ = True
    created_at = DateTimeField()

class Tag(Timestamped):
    code = StringField(primary_key=True)  # the only primary key
```

---

## 4. AST Operator Overloading Syntax

Accessing a field descriptor on a Model class returns a `ColumnRef` node. Python operators are overloaded to produce AST filter expressions:

```python
# Returns ColumnRef("views")
Article.views

# Returns BinaryOp(ColumnRef("views"), ">=", Literal(50))
Article.views >= 50
```

### Complete AST Expression Operators

```python
# Equality (==) -> "title = 'Python'"
Article.title == "Python"

# Inequality (!=) -> "views != 0"
Article.views != 0

# Less than (<) & Less than or equal (<=)
Article.views < 100
Article.views <= 100

# Greater than (>) & Greater than or equal (>=)
Article.views > 10
Article.views >= 10

# IN List (.in_([val1, val2]))
Article.id.in_([1, 2, 3])

# SQL LIKE Pattern (.like(pattern))
Article.title.like("%ORM%")

# Null Checks (.is_null() / .is_not_null())
Article.title.is_null()
Article.title.is_not_null()
```

---

## 5. Pydantic Schemas (`Model.to_pydantic()`)

Generate Pydantic v2 models from a model's fields for API request and response bodies. Install the extra first: `pip install "lunarphase-orm[pydantic]"`.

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

# Responses validate model instances directly (from_attributes)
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
- Defaults carry over. Callable and container defaults (`default=[]`) produce a fresh value for every validation, as for model instances.
- `StringField` columns are `VARCHAR(255)`, so the schema rejects longer strings, which MySQL and PostgreSQL would also reject.
- `include=` / `exclude=` select fields: `Author.to_pydantic(name="AuthorPublic", include=["id", "name"])`. Pass `name=` when you create more than one schema per mode, so the names in your OpenAPI document stay unique. The default names are `Author`, `AuthorCreate` and `AuthorUpdate`.
- Relations (`HasMany`, `BelongsTo`, ...) are not included.
- On `SoftDeletes` models, `deleted_at` appears only in `"read"` schemas unless you name it in `include=`, so clients cannot delete or restore rows by sending it.
- Calling `to_pydantic()` again with the same arguments returns the same class.
