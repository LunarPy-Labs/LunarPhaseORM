# Getting Started Tutorial

Welcome to **LunarPhaseORM**! This step-by-step tutorial guides you through setting up your environment, connecting to a database engine, defining models, performing CRUD operations, and building a full runnable application.

---

## 1. Installation

Install **LunarPhaseORM** from PyPI using `pip`:

```bash
pip install lunarphase-orm               # SQLite support (aiosqlite) included
pip install "lunarphase-orm[postgres]"   # + asyncpg for PostgreSQL
pip install "lunarphase-orm[mysql]"      # + aiomysql for MySQL
```

### Installation Verification

Verify the package installation in Python:

```python
import lunarphase
print(lunarphase.__version__)
# Output: 0.2.0
```

---

## 2. Database Connection Setup

LunarPhaseORM connects to databases via async drivers (`aiosqlite`, `asyncpg`, `aiomysql`). Initialize your engine using `create_engine()`:

```python
from lunarphase import create_engine

# SQLite (In-Memory for testing/prototyping)
engine = create_engine("sqlite:///:memory:")

# SQLite (File-based database)
engine = create_engine("sqlite:///app.db")

# PostgreSQL
engine = create_engine("postgres://user:password@localhost:5432/my_database")

# MySQL
engine = create_engine("mysql://user:password@localhost:3306/my_database")
```

---

### Seeing the SQL (`echo=True`)

Pass `echo=True` to print every statement LunarPhaseORM sends, with its parameters, plus `BEGIN` / `COMMIT` / `ROLLBACK`:

```python
engine = create_engine("sqlite:///app.db", echo=True)   # or later: engine.echo = True
```

```text
[lunarphase.sql] SELECT * FROM users WHERE users.age > ?  (18,)
```

- The output is the SQL the driver receives, so placeholders are `$1` on PostgreSQL and `%s` on MySQL. Parameter lists longer than 500 characters are shortened.
- Statements go to the standard `logging` logger `lunarphase.sql`. `echo=True` logs them at `INFO` and prints to stdout when your application has not configured logging. Without `echo`, you can still see them by enabling `DEBUG` for that logger:

  ```python
  import logging
  logging.getLogger("lunarphase.sql").setLevel(logging.DEBUG)
  ```

- The CLI accepts `--echo` as well: `lunarphase migrate --echo`.
- Parameters are logged as given, so avoid `echo=True` in production when they include personal data or secrets.

---

### Connection Pools

PostgreSQL and MySQL engines keep a pool of connections. Size and tune it with `create_engine()`:

```python
engine = create_engine(
    "postgresql://app:secret@db/app",
    pool_size=20,          # at most 20 connections
    pool_min_size=2,       # keep at least 2 open
    pool_recycle=1800,     # replace connections after 30 minutes (see below)
    connect_timeout=5,     # seconds to wait for a new connection
    connect_args={"server_settings": {"application_name": "api"}},  # anything else for the driver
)
```

| Option | PostgreSQL (`asyncpg.create_pool`) | MySQL (`aiomysql.create_pool`) | Default |
|---|---|---|---|
| `pool_size` | `max_size` | `maxsize` | 10 |
| `pool_min_size` | `min_size` | `minsize` | PostgreSQL 10 (at most `pool_size`), MySQL 1 |
| `pool_recycle` | `max_inactive_connection_lifetime`: closes connections **idle** this long | `pool_recycle`: replaces connections **older** than this; keep it below the server's `wait_timeout` | PostgreSQL 300 s, MySQL never |
| `connect_timeout` | `timeout` | `connect_timeout` | 60 s |
| `connect_args` | other keyword arguments, e.g. `ssl`, `command_timeout`, `server_settings` | other keyword arguments, e.g. `ssl`, `charset` | |

- SQLite uses a single connection, so the pool options are accepted and ignored there (the same code can run on SQLite in tests). `connect_args` go to `aiosqlite.connect()`, e.g. `{"timeout": 10}`.
- Values that come from the URL (host, user, database) or that LunarPhaseORM manages (`autocommit` on MySQL, `isolation_level` on SQLite) cannot be set in `connect_args`.

### Read Replicas

Send reads to replicas and everything else to the primary:

```python
engine = create_engine(
    "postgresql://app:secret@primary/app",
    replicas=["postgresql://app:secret@replica1/app", "postgresql://app:secret@replica2/app"],
)
```

- `SELECT` (and `WITH ... SELECT`) statements outside a transaction go to the replicas in turn. `INSERT`, `UPDATE`, `DELETE`, DDL, statements inside `engine.transaction()` and locking reads (`FOR UPDATE`, `FOR SHARE`) go to the primary.
- **Reading your own writes:** replicas lag behind the primary. After a task has written, its later reads go to the primary (`sticky=True`, the default), so a request that creates a row and reads it back sees it. Every request of an ASGI server runs in its own task, so this holds per request. Pass `sticky=False` to keep sending reads to the replicas.
- **Forcing the primary:** `with engine.primary():` (or `async with`) sends every statement of the block to the primary. Migrations and `make:migration` always use the primary.
- **Unreachable replicas:** when a replica cannot be reached, the read is retried on the next replica, or on the primary when none is left. The replica is left out for 30 seconds and a warning is logged on the `lunarphase` logger. Other errors (a bad query, a missing table) are raised as usual.
- Replicas use the same pool options as the primary. With `echo=True`, their statements are logged as `[replica 1] SELECT ...`.
- `engine.disconnect()` closes the replicas too.

---

### Type Hints

LunarPhaseORM ships type hints (a `py.typed` marker), so editors and type checkers (mypy, pyright) understand queries:

```python
users = await User.where(User.age > 18).all()      # List[User]
first = await User.query().first()                  # Optional[User]
rows = await User.query().values("name")            # List[Dict[str, Any]]
engine: DatabaseEngine = create_engine("sqlite:///app.db")
```

Field values read from an instance (`user.age`) are typed `Any`.

---

## 3. Defining Your First Model

Models derive from `lunarphase.Model`. Declare database table attributes using field descriptors (`PrimaryKeyField`, `StringField`, `IntegerField`, etc.):

```python
from lunarphase import Model, PrimaryKeyField, StringField, IntegerField, BooleanField

class User(Model):
    __tablename__ = "users"  # Database table name

    id = PrimaryKeyField()
    name = StringField(nullable=False)
    email = StringField(nullable=False)
    age = IntegerField(default=18)
    is_active = BooleanField(default=True)
```

---

## 4. Complete CRUD Syntax Tutorial

### Step 4.1: Creating Records (`INSERT`)

You can create records using `Model.create()` or by instantiating the model class and calling `await user.save()`:

```python
async def create_users_tutorial():
    # Method A: Classmethod creation (Saves directly to DB)
    alice = await User.create(name="Alice", email="alice@example.com", age=25)
    print(f"Created Alice with ID: {alice.id}")

    # Method B: Instantiate first, then save
    bob = User(name="Bob", email="bob@example.com", age=30)
    await bob.save()
    print(f"Created Bob with ID: {bob.id}")
```

### Step 4.2: Querying Records (`SELECT`)

Fetch records using the fluent `QueryBuilder` API:

```python
async def query_users_tutorial():
    # Fetch all records
    all_users = await User.all()
    print("Total users:", len(all_users))

    # Single record lookup by condition
    alice = await User.where(User.name == "Alice").first()
    print("Found Alice:", alice.email)

    # Filtered dataset lookup
    adults = await User.where(User.age >= 21).order_by("age", "desc").all()
    for user in adults:
        print(f"User: {user.name}, Age: {user.age}")

    # List filter using __in
    selected = await User.where(id__in=[1, 2, 3]).all()
```

### Step 4.3: Updating Records (`UPDATE`)

LunarPhaseORM includes **Rust-Powered Selective Field Tracking**. Only attributes you modify are included in the SQL `UPDATE` statement:

```python
async def update_user_tutorial():
    # 1. Fetch user from DB
    user = await User.where(User.name == "Alice").first()

    # 2. Modify attribute
    user.age = 26

    # 3. Save modifications
    # Executes: UPDATE users SET age = 26 WHERE id = 1;
    await user.save()
    print("Alice updated successfully!")
```

> **Performance Note**: Calling `user.save()` without modifying any attributes executes **zero** SQL queries!

### Step 4.4: Deleting Records (`DELETE`)

Delete records from the database using `.delete()`:

```python
async def delete_user_tutorial():
    user = await User.where(User.name == "Bob").first()
    if user:
        await user.delete()
        print("Bob deleted successfully!")
```

---

## 5. Full Runnable Quickstart Example

Copy and run this complete script to see LunarPhaseORM in action:

```python
import asyncio
from lunarphase import (
    Model, PrimaryKeyField, StringField, IntegerField,
    create_engine, get_engine
)

# 1. Define Model
class Product(Model):
    __tablename__ = "products"

    id = PrimaryKeyField()
    name = StringField(nullable=False)
    price = IntegerField(default=0)

async def main():
    # 2. Setup In-Memory SQLite Engine
    engine = create_engine("sqlite:///:memory:")
    
    # 3. Create table schema manually for testing
    await engine.execute("""
        CREATE TABLE products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name VARCHAR(255) NOT NULL,
            price INTEGER DEFAULT 0
        );
    """)

    # 4. Create Products
    p1 = await Product.create(name="Laptop", price=1200)
    p2 = await Product.create(name="Smartphone", price=800)
    p3 = await Product.create(name="Headphones", price=150)

    print(f"Created products: {p1.name}, {p2.name}, {p3.name}")

    # 5. Query Products with Filter & Order
    items = await Product.where(Product.price >= 500).order_by("price", "desc").all()
    print("\nProducts priced >= 500:")
    for item in items:
        print(f" - {item.name}: ${item.price}")

    # 6. Update Product (Selective Field Update)
    p1.price = 1100
    await p1.save()
    print(f"\nUpdated {p1.name} price to ${p1.price}")

    # 7. Count Products
    total_count = await Product.where(Product.price > 0).count()
    print(f"\nTotal products count: {total_count}")

    # 8. Clean up engine connection
    await engine.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
```
