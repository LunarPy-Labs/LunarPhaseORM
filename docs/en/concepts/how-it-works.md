# How LunarPhaseORM works

The tutorial shows what to write. This page explains what happens underneath, in plain words, so you can predict what LunarPhaseORM will do and understand its errors. For the code-level details, see [Core Architecture](../architecture.md).

---

## 1. From a line of Python to SQL and back

```mermaid
flowchart LR
    A["Post.where(Post.published == True)"] --> B["Query object"]
    B -->|"await .all()"| C["Compiler:<br>SQL for this database"]
    C --> D["Engine:<br>picks a connection"]
    D --> E["Driver:<br>aiosqlite, asyncpg or aiomysql"]
    E --> F[("Database")]
    F -->|rows| G["Hydrator:<br>rows become Post objects"]
```

1. **Conditions are objects.** `Post.published` is a *field*, not a value, and it redefines `==`, `<`, `in_()` and the others. `Post.published == True` therefore does not compare anything; it builds a small description of the condition: "column `published`, operator `=`, value `True`".
2. **The query object collects the parts.** `where()`, `order_by()`, `limit()` and the others each return a new query with one more part. Nothing has touched the database yet.
3. **`await` compiles the query** into the SQL of the engine's database. The same query becomes `WHERE posts.published = ?` on SQLite, `= $1` on PostgreSQL and `= %s` on MySQL. Values are never pasted into the SQL text; they travel separately, which is what makes SQL injection impossible.
4. **The engine picks a connection:** the one of the current transaction, one from the pool, or a read replica (see [section 5](#5-engines-and-connections)).
5. **The driver** sends the SQL and returns rows.
6. **The hydrator** turns rows into objects. It converts values on the way: JSON text becomes `dict` or `list`, `0`/`1` becomes `bool`, and on SQLite, text becomes `datetime`.

## 2. The life of an object

```mermaid
stateDiagram-v2
    [*] --> New: Author(...)
    New --> Clean: save() runs INSERT
    [*] --> Clean: loaded by a query
    Clean --> Dirty: an attribute changes
    Dirty --> Clean: save() runs UPDATE
    Dirty --> Clean: discard_changes()
    Clean --> Deleted: delete() runs DELETE
```

- **New:** built in Python, not in the database yet. Its `id` is `None`, so `save()` knows it must `INSERT`.
- **Clean:** the object matches its row. When it is loaded or saved, LunarPhaseORM keeps a **snapshot**: a copy of its values at that moment.
- **Dirty:** an attribute differs from the snapshot. `save()` compares each value with the snapshot and sends an `UPDATE` with only the changed columns. If nothing changed, it sends nothing at all.
- Lists and dictionaries in `JSONField`s are copied into the snapshot, so changing them in place, as in `post.data["key"] = 1`, is noticed too.

## 3. Loading related rows

A relation can be loaded in four ways:

| Way | When the query runs | Kept on the object |
|---|---|---|
| **Lazy:** `await post.author` on a single object | at that line | no |
| **Sibling loading:** the same, on an object that came from a query with several rows | at the first access, for **all** objects of that result | yes |
| **Eager:** `Post.with_relations("author")` | right after the main query | yes |
| **Concurrent:** `asyncio.gather(*(a.posts for a in authors))` | once, for every access waiting at that moment | no |

Sibling loading is what keeps a plain loop from running one query per row:

```text
authors = await Author.all()       SELECT * FROM authors                          → Ada, Grace, Linus
await authors[0].posts             SELECT * FROM posts WHERE author_id IN (1,2,3)  → split among the three
await authors[1].posts             (memory)
await authors[2].posts             (memory)
```

Objects of one result remember each other weakly: keeping one object does not keep the whole result in memory.

## 4. Transactions and the Unit of Work

A **transaction** (`async with engine.transaction():`) reserves one connection for the block, so every statement in it runs on the same connection between `BEGIN` and `COMMIT`. An exception leaving the block sends `ROLLBACK` instead. A transaction inside another one becomes a `SAVEPOINT`, which can be rolled back on its own.

A **Unit of Work** (`async with UnitOfWork().begin():`) adds three things on top:

```mermaid
sequenceDiagram
    participant C as Your code
    participant U as Unit of Work
    participant D as Database
    C->>U: begin()
    C->>D: queries
    D-->>C: objects, tracked, one per row
    C->>C: change attributes, register new or deleted objects
    C->>U: block ends
    U->>D: BEGIN
    U->>D: INSERT, batched UPDATE, DELETE
    U->>D: COMMIT
    Note over U,D: on an error: ROLLBACK, and objects get their old values back
```

1. **Identity map:** inside the block, a row is always the same Python object, however you load it.
2. **Tracking:** loaded objects are watched, and the changed ones are saved at the end, without `save()`.
3. **One commit:** everything is written in one transaction. Changes of the same columns on several rows are sent as one batched statement.

## 5. Engines and connections

- **SQLite:** one connection, shared by all tasks. Statements run one after another, and while a task has a transaction open, the others wait for it to end. The driver, aiosqlite, runs SQLite in a background thread so your program is not blocked while SQLite works.
- **PostgreSQL and MySQL:** a pool of connections, shared by all the tasks of the process ([details](../getting-started.md#connection-pools)).
- **Read replicas:** reads outside transactions go to the replicas, everything else to the primary. After a task writes, its reads go to the primary too, so it sees its own changes.
- **The default engine:** `create_engine()` makes the new engine the default one, which is how models find the database without being told.

## 6. Migrations

```mermaid
flowchart LR
    M["Your models"] --> C{"make:migration<br>compares"}
    S["The database's<br>current tables"] --> C
    C --> F["Migration file:<br>upgrade() and downgrade()<br>in that database's SQL"]
    F -->|"migrate"| D[("Database")]
    D --> T["_lunarphase_migrations:<br>name and batch of<br>every migration that ran"]
```

- `make:migration` reads your models and the database's actual tables, columns, indexes and foreign keys, and writes the SQL that turns one into the other. That SQL belongs to the database it read ([why it matters](../tutorial/10-production.md#migrations-belong-to-one-kind-of-database)).
- `migrate` runs the files that are not recorded yet, oldest first. Each one runs in a transaction together with its record, so a failing migration leaves nothing half-done (except on MySQL, which cannot roll back `CREATE` or `ALTER`).

## 7. Where Rust fits

LunarPhaseORM ships an optional compiled extension, written in Rust, that compares models with the database for `make:migration`. Everything has a pure-Python version too, and the test suite runs both. Setting `LUNARPHASE_DISABLE_RUST=1` uses Python only. The speed of everyday queries comes from the Python design: generated hydrators, sibling loading and batched writes ([measurements](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/BENCHMARK.md)).
