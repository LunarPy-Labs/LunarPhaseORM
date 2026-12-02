# Connecting to a database

This guide covers everything between your program and the database server: drivers, URLs, the engine and its options, logging, connection pools, read replicas and type hints.

!!! tip "New to LunarPhaseORM?"

    Start with the [tutorial](tutorial/index.md). [Chapter 1](tutorial/01-first-program.md) installs LunarPhaseORM and connects to a database step by step.

---

## Install a driver

| Database | Install | Driver |
|---|---|---|
| SQLite | `pip install lunarphase-orm` | aiosqlite, always included |
| PostgreSQL | `pip install "lunarphase-orm[postgres]"` | asyncpg |
| MySQL | `pip install "lunarphase-orm[mysql]"` | aiomysql, plus `cryptography` for MySQL 8's default authentication |

## Database URLs

| Database | URL forms |
|---|---|
| SQLite | `sqlite:///app.db` (relative to the current folder), `sqlite:////var/data/app.db` (absolute: four slashes), `sqlite:///:memory:` (in memory, gone when the engine disconnects) |
| PostgreSQL | `postgresql://user:password@host:5432/dbname`; `postgres://` and `postgresql+asyncpg://` work too |
| MySQL | `mysql://user:password@host:3306/dbname`; `mysql+aiomysql://` works too |

- The port can be left out when it is the default (5432, 3306).
- Special characters in the user name or password must be percent-encoded: `urllib.parse.quote(password, safe="")` turns `p@ss` into `p%40ss`.
- An unsupported scheme raises `ValueError`.

## Create the engine

```python
from lunarphase import create_engine

engine = create_engine("postgresql://app:secret@localhost/app")
```

- **`create_engine()` makes the engine the default.** Models use the default engine, so queries need no engine argument. `set_engine(engine)` switches the default later, and `get_engine()` returns it.
- **Connecting is automatic.** The first query opens the connection (or the pool). `await engine.disconnect()` closes it; do that when your program ends.
- **`async with`** connects at the start of the block and disconnects at the end, which suits scripts:

    ```python
    async with create_engine("sqlite:///app.db") as engine:
        ...
    ```

- **Web frameworks** connect at startup and disconnect at shutdown for you ([Web frameworks](web-frameworks.md)).
- **Several databases:** queries always use the default engine. `save()` and `delete()` accept `engine=` to write through another one.

### Options

```python
engine = create_engine(
    url,
    echo=False,           # print every statement (see below)
    pool_size=None,       # PostgreSQL / MySQL: maximum connections (default 10)
    pool_min_size=None,   # connections kept open
    pool_recycle=None,    # seconds: renew connections
    connect_timeout=None, # seconds to wait for a new connection
    connect_args=None,    # anything else for the driver
    replicas=None,        # read replica URLs
    sticky=True,          # after a write, read from the primary
)
```

Each option is explained below: [echo](#seeing-the-sql), [pools](#connection-pools), [replicas](#read-replicas).

## Run SQL yourself

The engine runs SQL directly when you need something the query builder does not offer:

```python
rows = await engine.fetch_all("SELECT id, name FROM users WHERE age > ?", (18,))   # list of dicts
row = await engine.fetch_one("SELECT COUNT(*) AS n FROM users")                     # dict or None
await engine.execute("UPDATE users SET active = ? WHERE last_login < ?", (False, cutoff))
await engine.execute_many("INSERT INTO tags (name) VALUES (?)", [("a",), ("b",)])
```

- Write `?` placeholders on every database; they become `$1` on PostgreSQL and `%s` on MySQL.
- Pass values as parameters, never by formatting them into the SQL string.
- To get model objects from your own SQL, use `await User.raw(sql, params)` ([Querying](query-builder.md#subqueries-and-raw-sql)).
- `engine.transaction()` groups statements ([Transactions](unit-of-work.md)).

## Seeing the SQL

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
- Other messages, such as an unreachable replica, go to the `lunarphase` logger.

## Connection pools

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

- Each process has its own pool. With several workers (`uvicorn --workers 4`), the total is workers × `pool_size`; keep it below the database's connection limit ([Going to production](tutorial/10-production.md#the-connection-pool)).
- SQLite uses a single connection, so the pool options are accepted and ignored there (the same code can run on SQLite in tests). `connect_args` go to `aiosqlite.connect()`, e.g. `{"timeout": 10}`.
- Values that come from the URL (host, user, database) or that LunarPhaseORM manages (`autocommit` on MySQL, `isolation_level` on SQLite) cannot be set in `connect_args`.
- **PgBouncer and cloud poolers** in transaction mode conflict with asyncpg's prepared statement cache. Turn the cache off with `connect_args={"statement_cache_size": 0}`, or use PgBouncer 1.21+ with `max_prepared_statements` set.

## Read replicas

Send reads to replicas and everything else to the primary:

```python
engine = create_engine(
    "postgresql://app:secret@primary/app",
    replicas=["postgresql://app:secret@replica1/app", "postgresql://app:secret@replica2/app"],
)
```

- **What goes where:** `SELECT` (and `WITH ... SELECT`) statements outside a transaction go to the replicas in turn. `INSERT`, `UPDATE`, `DELETE`, DDL, statements inside `engine.transaction()` and locking reads (`FOR UPDATE`, `FOR SHARE`) go to the primary.
- **Reading your own writes:** replicas lag behind the primary. After a task has written, its later reads go to the primary (`sticky=True`, the default), so a request that creates a row and reads it back sees it. Every request of an ASGI server runs in its own task, so this holds per request. Pass `sticky=False` to keep sending reads to the replicas.
- **Forcing the primary:** `with engine.primary():` (or `async with`) sends every statement of the block to the primary. Migrations and `make:migration` always use the primary.
- **Unreachable replicas:** when a replica cannot be reached, the read is retried on the next replica, or on the primary when none is left. The replica is left out for 30 seconds and a warning is logged on the `lunarphase` logger. Other errors (a bad query, a missing table) are raised as usual.
- Replicas use the same pool options as the primary. With `echo=True`, their statements are logged as `[replica 1] SELECT ...`.
- `engine.disconnect()` closes the replicas too.

## Type hints

LunarPhaseORM ships type hints (a `py.typed` marker), so editors and type checkers (mypy, pyright) understand queries:

```python
users = await User.where(User.age > 18).all()      # List[User]
first = await User.query().first()                  # Optional[User]
rows = await User.query().values("name")            # List[Dict[str, Any]]
engine: DatabaseEngine = create_engine("sqlite:///app.db")
```

Field values read from an instance (`user.age`) are typed `Any`.
