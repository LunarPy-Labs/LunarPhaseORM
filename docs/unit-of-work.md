# Unit of Work & Transactions Tutorial

This document details session management, identity mapping (`IdentityMap`), atomic transaction boundaries (`UnitOfWork`), and snapshot isolation.

---

## 1. Identity Map (`IdentityMap`)

The `IdentityMap` maintains in-memory object identity within a session scope. Inside `async with session.begin():`, multiple queries fetching the same record (`model`, `primary_key`) return the exact same Python object instance:

```python
from lunarphase import Model, PrimaryKeyField, StringField, UnitOfWork

class User(Model):
    id = PrimaryKeyField()
    name = StringField()

session = UnitOfWork()

async with session.begin():
    user1 = await User.where(id=1).first()
    user2 = await User.where(User.name == user1.name).first()
    assert user1 is user2  # one object per row inside the session

    # Instances loaded inside the session are tracked: this change is saved
    # automatically when the block commits, no register_dirty() needed.
    user1.name = "Renamed"
```

Outside a `begin()` block, every query returns fresh instances.

---

## 2. Unit of Work Transaction Engine

`UnitOfWork` manages dirty state tracking and transaction boundaries across multiple operations.

### Basic Transaction Syntax

```python
from lunarphase import UnitOfWork, create_engine, Model, PrimaryKeyField, StringField, IntegerField

engine = create_engine("sqlite:///app.db")
session = UnitOfWork(engine)

async def transaction_tutorial():
    # Atomic transaction scope
    async with session.begin():
        # 1. Register new user
        alice = User(name="Alice", age=25)
        session.register_new(alice)

        # 2. Register another new user
        bob = User(name="Bob", age=30)
        session.register_new(bob)

        # Exiting context block automatically calls await session.commit()!
```

---

## 3. Registration Methods Reference

| Method Signature | Description | Example Syntax |
|---|---|---|
| `session.register_new(instance)` | Registers new instance for `INSERT` on commit | `session.register_new(user)` |
| `session.register_dirty(instance)` | Registers modified instance for `UPDATE` on commit | `session.register_dirty(user)` |
| `session.register_deleted(instance)` | Registers instance for `DELETE` on commit | `session.register_deleted(user)` |

---

## 4. Automatic Rollback & Error Handling

If an exception occurs within `async with session.begin():`, `UnitOfWork` automatically catches the error, executes `await session.rollback()`, and propagates the exception safely:

```python
async def error_rollback_tutorial():
    session = UnitOfWork(engine)

    try:
        async with session.begin():
            user = User(name="Charlie", age=40)
            session.register_new(user)

            # Simulate an unexpected error
            raise ValueError("Something went wrong during checkout!")

    except ValueError as e:
        print("Transaction rolled back safely:", e)
        # Database remains clean and unaffected!
```

On rollback, pending registrations are discarded and unsaved changes on tracked instances are reverted (`instance.discard_changes()`).

### Atomic Commits

`commit()` (called when the block exits normally) runs every `INSERT`, `UPDATE` and `DELETE` inside a single database transaction. If any statement fails:

- the database transaction is rolled back, so no partial writes remain;
- in-memory objects are restored to their pre-commit state (for example, a new object's generated `id` goes back to `None`);
- the registrations are kept, so you can fix the problem and call `commit()` again.

**Changed rows are written in batches.** Consecutive changed objects of one model whose changes touch the same columns share one batched `UPDATE` (`executemany` on SQLite and PostgreSQL, `CASE` statements on MySQL). The order of the writes is kept, and only changed columns are sent. Objects of a model with save or update hooks, or with its own `save()`, are saved one by one so that those run. Changing a field of 1000 loaded rows and committing takes about 4 ms on SQLite, against about 33 ms with `save()` per object.

Instances stay tracked after a successful `commit()` (and after `rollback()`): a change made later in the same block is written by the next `commit()` or when the block ends. Objects inserted by a commit are tracked from then on; deleted ones are not.

`commit()` with nothing to write does not touch the database.

You can also open a transaction directly on the engine:

```python
async with engine.transaction():
    await alice.save()
    await bob.save()  # both rows are written, or neither
```

> **MySQL note:** MySQL commits DDL statements (`CREATE`, `ALTER`, `DROP`) implicitly, so they cannot be rolled back.

### Nested Transactions (Savepoints)

A `transaction()` inside another one is a **savepoint**. If the inner block raises, only its own changes are rolled back; when you catch the exception, the outer transaction goes on and can still commit:

```python
async with engine.transaction():
    order = await Order.create(total=120)
    try:
        async with engine.transaction():  # SAVEPOINT
            await Coupon.create(code="WELCOME", order_id=order.id)
    except IntegrityError:  # e.g. the coupon code is already taken
        pass  # ROLLBACK TO SAVEPOINT: only the coupon is gone
    await Payment.create(order_id=order.id)
# COMMIT: the order and the payment are saved
```

This also works on PostgreSQL, which otherwise refuses every statement in a transaction after one has failed. Savepoints nest to any depth, and the outer transaction still decides: if it rolls back, everything inside it is rolled back too.

`bulk_create()` and `UnitOfWork.commit()` use a savepoint when they run inside a transaction, so a failure leaves no partial rows behind.

Pass `savepoint=False` to join the outer transaction instead, which saves the `SAVEPOINT` and `RELEASE` statements; then the inner block's changes stay when its exception is caught.

**Concurrent tasks.** Tasks started inside a transaction (for example with `asyncio.gather`) share it, and their nested blocks share its savepoints. If a nested block fails after another task wrote inside it, or while another task's nested block is still open, rolling back to the savepoint would undo that task's work too. LunarPhaseORM then rolls back the **whole** transaction and raises `RuntimeError` when the outer block ends, so no task's work is lost silently. Only SQLite runs statements of several tasks on one connection; asyncpg and aiomysql allow one statement at a time per connection.

## 5. In Web Applications

Web framework integrations give every HTTP request its own `UnitOfWork`, committed before the response is sent and rolled back for error responses. See [Web Frameworks](web-frameworks.md) for FastAPI, Starlette, Litestar and Sanic.
