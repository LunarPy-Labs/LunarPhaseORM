# Syntax Cheat Sheet & API Quick Reference

This document provides a concise, copy-paste ready syntax reference for all core features of **LunarPhaseORM**.

---

## 1. Package Imports

```python
from lunarphase import (
    # Core Base Model
    Model,
    ModelBase,
    SoftDeletes,
    
    # Field Descriptors
    PrimaryKeyField,
    StringField,
    IntegerField,
    FloatField,
    BooleanField,
    DateTimeField,
    JSONField,
    ForeignKeyField,
    Index,
    
    # Relationships
    HasMany,
    BelongsTo,
    HasOne,
    BelongsToMany,
    
    # Database Engine Setup
    create_engine,
    get_engine,
    set_engine,
    SQLiteEngine,
    
    # Query Builder & Batcher
    QueryBuilder,
    DeferredAutoBatcher,
    
    # Unit of Work & Identity Map
    UnitOfWork,
    IdentityMap,
    
    # CLI & Migration Runner
    MigrationRunner,

    # Seeders & factories
    Seeder,
    Factory,
)
```

---

## 2. Database Connection

```python
# SQLite (In-Memory)
engine = create_engine("sqlite:///:memory:")

# SQLite (File-based)
engine = create_engine("sqlite:///app.db")

# PostgreSQL
engine = create_engine("postgres://user:pass@localhost:5432/dbname")

# MySQL
engine = create_engine("mysql://user:pass@localhost:3306/dbname")

# Pool settings and read replicas (SELECTs outside transactions go to replicas)
engine = create_engine(
    "postgresql://user:pass@primary/db",
    pool_size=20, pool_recycle=1800, connect_timeout=5,
    replicas=["postgresql://user:pass@replica1/db"],
)
with engine.primary():   # force the primary for a block
    ...

# Print every SQL statement (logger "lunarphase.sql")
engine = create_engine("sqlite:///app.db", echo=True)
```

---

## 3. Model & Field Declarations

```python
from lunarphase import (
    Model, PrimaryKeyField, StringField, IntegerField,
    FloatField, BooleanField, DateTimeField, JSONField,
    HasMany, BelongsTo
)

class User(Model):
    __tablename__ = "users"  # Optional; defaults to "users"

    id = PrimaryKeyField()
    username = StringField(nullable=False, unique=True)   # UNIQUE index
    email = StringField(nullable=False, index=True)       # plain index
    age = IntegerField(default=18)
    balance = FloatField(default=0.0)
    is_active = BooleanField(default=True)
    metadata = JSONField(nullable=True, default={})
    
    # Relationships
    posts = HasMany(lambda: Post, foreign_key="user_id")

class Post(Model):
    __tablename__ = "posts"

    id = PrimaryKeyField()
    # FOREIGN KEY constraint; deleting the user deletes their posts
    user_id = ForeignKeyField(User, on_delete="CASCADE", nullable=False)
    title = StringField(nullable=False)
    content = StringField(nullable=True)
    
    # Relationships (foreign_key= found from user_id)
    author = BelongsTo(User)
```

---

## 4. CRUD Operations (Active Record)

```python
# --- CREATE ---
# Method A: Classmethod create (saves immediately)
user = await User.create(username="alice", email="alice@example.com", age=25)

# Method B: Instantiate and save
user = User(username="bob", email="bob@example.com", age=30)
await user.save()

# --- READ ---
# Fetch all records
all_users = await User.all()

# Fetch first matching record
user = await User.where(username="alice").first()

# Fetch filtered list
adults = await User.where(User.age >= 18).all()

# --- UPDATE (Selective Dirty Field Tracking) ---
user = await User.where(id=1).first()
user.age = 26  # Plain attribute; compared with the snapshot on save()
await user.save()  # Executes: UPDATE users SET age = 26 WHERE id = 1;

# --- DELETE ---
user = await User.where(id=1).first()
await user.delete()  # Executes: DELETE FROM users WHERE id = 1;

# --- HOOKS (plain or async methods) ---
class Article(Model):
    title = StringField()
    slug = StringField()

    def before_save(self):           # also before_create / before_update / before_delete
        self.slug = slugify(self.title)

    async def after_create(self):    # after_* hooks run in the write's transaction
        await AuditLog.create(article_id=self.id)

# --- SOFT DELETES ---
class Post(SoftDeletes):             # adds a nullable deleted_at column
    title = StringField()

await post.delete()                  # sets deleted_at; Post queries leave the row out
await Post.with_trashed().all()      # or .only_trashed()
await post.restore()
await post.force_delete()            # DELETE for good
```

---

## 5. Query Builder Fluent API

```python
# Select specific columns
users = await User.select("id", "username").all()

# Single & Multiple WHERE conditions
users = await User.where(User.age >= 18, User.is_active == True).all()

# Kwarg filter & IN clause expansion
users = await User.where(username="alice", id__in=[1, 2, 3]).all()

# Ordering, Limit & Offset
users = await (
    User.where(User.age >= 18)
    .order_by("username", "asc")
    .limit(10)
    .offset(20)
    .all()
)

# NULLs last on every database; sort by an expression
users = await User.query().order_by("last_login", "desc", nulls="last").all()
users = await User.query().order_by(User.username.lower()).all()

# Counting & Existence
total_count = await User.where(User.age >= 18).count()
is_exists = await User.where(username="alice").exists()

# Pagination: returns (items, total_count, total_pages)
items, total, pages = await User.where(User.age >= 18).paginate(page=1, per_page=10)

# Eager Loading Relationships
users_with_posts = await User.with_relations("posts").all()
```

---

## 6. AST Filter Operators

| Syntax Operator | Compiled SQL | Example Code |
|---|---|---|
| `User.field == val` | `field = ?` | `User.where(User.username == "alice")` |
| `User.field != val` | `field != ?` | `User.where(User.age != 18)` |
| `User.field < val` | `field < ?` | `User.where(User.age < 18)` |
| `User.field <= val` | `field <= ?` | `User.where(User.age <= 18)` |
| `User.field > val` | `field > ?` | `User.where(User.age > 18)` |
| `User.field >= val` | `field >= ?` | `User.where(User.age >= 18)` |
| `User.field.in_([a, b])` | `field IN (?, ?)` | `User.where(User.id.in_([1, 2, 3]))` |
| `User.field.like("%val%")` | `field LIKE ?` | `User.where(User.email.like("%@gmail.com"))` |
| `User.field.is_null()` | `field IS NULL` | `User.where(User.metadata.is_null())` |
| `User.field.is_not_null()` | `field IS NOT NULL` | `User.where(User.email.is_not_null())` |
| `User.field.not_in([a, b])` | `field NOT IN (?, ?)` | `User.where(User.id.not_in([1, 2]))` |
| `User.field.not_like(p)` | `field NOT LIKE ?` | `User.where(User.email.not_like("%@test.%"))` |
| `User.field.between(a, b)` | `field BETWEEN ? AND ?` | `User.where(User.age.between(18, 30))` |
| `User.field.ilike(p)` | case-insensitive LIKE on every database | `User.where(User.email.ilike("%@GMAIL.com"))` |
| `User.field.like(p, case_sensitive=True)` | case-sensitive LIKE on every database | `User.where(User.code.like("AB%", case_sensitive=True))` |
| `User.field.lower()` / `.upper()` | `LOWER(field)` / `UPPER(field)` | `User.where(User.email.lower() == "ada@example.com")` |
| `a / b` | true division, `NULL` when `b` is 0 | `Item.where(Item.price / Item.weight > 10)` |
| `(cond1) & (cond2)` | `cond1 AND cond2` | `User.where((User.age > 18) & (User.vip == True))` |
| `(cond1) \| (cond2)` | `cond1 OR cond2` | `User.where((User.role == "admin") \| (User.vip == True))` |
| `~(cond)` | `NOT (cond)` | `User.where(~(User.country == "ID"))` |
| `User.field.in_(subquery)` | `field IN (SELECT ...)` | `User.where(User.id.in_(Order.query().select(Order.user_id)))` |
| `Raw("sql ?", value)` | `(sql ?)` | `User.where(Raw("lower(name) = ?", "ada"))` |
| `Product.attrs["a"]["b"] > 1` | JSON path (per dialect) | `Product.where(Product.attrs["dims"]["w"] > 100)` |
| `q1.union(q2)` / `.union_all` / `.intersect` / `.except_` | `q1 UNION q2` | `User.where(city="Paris").union(User.where(User.age >= 18))` |
| `q.cte("name")` + `from_cte()` / `join()` | `WITH name AS (...)` | `User.query().from_cte(User.where(User.age >= 18).cte("adults"))` |

```python
# Aggregates & grouping (values() returns dicts)
from lunarphase import Count, Sum
total = await Order.where(status="paid").sum(Order.total)
rows = await Order.query().group_by(Order.user_id).having(Count() > 3).values(Order.user_id, Count())

# Bulk writes
await User.bulk_create([{"name": "Ada"}, {"name": "Bob"}])
await User.bulk_update(users)        # changed columns of loaded instances, batched
await Post.where(Post.id == 1).update(views=Post.views + 1)
await Session.where(Session.expired == True).delete()
```

---

## 7. Relationships & Auto-Batching

```python
# Accessing HasMany relationship (lazy loaded)
author = await Author.where(id=1).first()
posts = await author.posts

# Sibling loading: a plain loop runs ONE "WHERE author_id IN (...)" query in total
authors = await Author.all()
for a in authors:
    posts = await a.posts          # loaded for all authors on the first access, then cached
a.clear_relation_cache("posts")   # forget cached relations to re-query
authors = await Author.query().sibling_loading(False).all()   # opt out

# Accessing BelongsTo relationship
post = await Post.where(id=10).first()
author = await post.author

# Eager Loading (Zero N+1 Queries)
authors = await Author.with_relations("posts").all()
for author in authors:
    for post in await author.posts:  # served from memory, no query
        print(author.name, post.title)

# Nested eager loading: one query per relation and level
authors = await Author.with_relations("posts.comments.author", "posts.tags").all()

# Many-to-many through a pivot model (or through="table_name")
class Post(Model):
    tags = BelongsToMany(lambda: Tag, through=lambda: PostTag)

tags = await post.tags
await post.tags.attach(python, sql)    # instances or primary keys
await post.tags.detach(sql)            # or detach() for all
await post.tags.sync([python, rust])   # {"attached": [...], "detached": [...]}
```

---

## 8. Unit of Work & Transactions

```python
from lunarphase import UnitOfWork, create_engine

engine = create_engine("sqlite:///app.db")
uow = UnitOfWork(engine)

# Atomic Transaction Scope (Auto-commit on success, Auto-rollback on exception)
async with uow.begin():
    user = User(username="charlie", email="charlie@example.com")
    uow.register_new(user)
    
    post = Post(user_id=user.id, title="First Post")
    uow.register_new(post)

# Engine transactions; a nested one is a savepoint
async with engine.transaction():
    await Order.create(total=120)
    try:
        async with engine.transaction():   # SAVEPOINT
            await Coupon.create(code="WELCOME")
    except Exception:
        pass                               # only the coupon is rolled back
```

---

## 9. Web Frameworks & Pydantic Schemas

```python
# Pydantic v2 schemas from a model (pip install "lunarphase-orm[pydantic]")
UserOut = User.to_pydantic()            # responses
UserIn = User.to_pydantic("create")     # request bodies, no auto-increment id
UserPatch = User.to_pydantic("update")  # PATCH bodies, every field optional

# FastAPI (pip install "lunarphase-orm[fastapi]")
from lunarphase.integrations.fastapi import UnitOfWorkDep, get_or_404, setup
setup(app)   # one UnitOfWork per request, committed before the response is sent

# Starlette / any ASGI app
from lunarphase.integrations.asgi import UnitOfWorkMiddleware, engine_lifespan
app = Starlette(routes=routes, middleware=[Middleware(UnitOfWorkMiddleware)], lifespan=engine_lifespan(engine))

# Litestar (pip install "lunarphase-orm[litestar]")
from lunarphase.integrations.litestar import LunarPhasePlugin
app = Litestar(route_handlers, plugins=[LunarPhasePlugin()])

# Sanic (pip install "lunarphase-orm[sanic]")
from lunarphase.integrations.sanic import setup
setup(app)   # the request's unit of work is request.ctx.uow
```

---

## 10. CLI Migration Commands

```bash
# Check migration status
lunarphase status

# Generate auto-diff migration file
lunarphase make:migration "create_users_table"

# Apply pending migrations
lunarphase migrate

# Roll back the last batch (everything the last `migrate` applied)
lunarphase rollback               # also: rollback --step 2, rollback --batch 3

# Roll back everything / roll back and migrate again / drop every table and migrate
lunarphase reset
lunarphase refresh                # also: refresh --step 1
lunarphase fresh                  # asks for confirmation; --force in scripts

# Seeders (seeders/ directory) and seeding after migrating
lunarphase make:seeder DatabaseSeeder
lunarphase db:seed                # also: db:seed --class UserSeeder
lunarphase fresh --force --seed   # also on migrate / refresh; --seeder Name
```

```python
# Factories and seeders
class AuthorFactory(Factory[Author]):
    model = Author
    def definition(self, n):
        return {"name": f"Author {n}"}

await AuthorFactory.create(name="Ada")        # also create_many(10), make(), make_many(3)

class DatabaseSeeder(Seeder):
    async def run(self):
        await self.call("UserSeeder", "PostSeeder")
```

Laravel-style names work too: `migrate:rollback`, `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `migrate:status`, `seed`.
