# Transactions and the Unit of Work

A **transaction** makes several statements succeed or fail together. A **Unit of Work** goes further: it tracks the objects you load and change, and saves every change in one transaction at the end. This guide covers both, including savepoints, concurrent tasks and failures.

!!! tip "New to LunarPhaseORM?"

    [Chapter 7](tutorial/07-transactions.md) of the tutorial introduces transactions and the Unit of Work with a worked example.

---

## Transactions

```python
async with engine.transaction():
    await alice.save()
    await bob.save()   # both rows are written, or neither
```

- **Commit:** when the block finishes normally, the transaction is committed.
- **Rollback:** when an exception leaves the block, the transaction is rolled back and the exception continues, so your code still sees it. Catching the exception **inside** the block means the block finishes normally, and everything is committed.
- **One connection:** every statement in the block runs on the same connection, reserved for the block. Model methods (`save()`, `create()`, queries) find it on their own.
- `engine` is the engine from `create_engine()`; `get_engine()` returns it anywhere.

!!! note "MySQL and DDL"

    MySQL commits `CREATE`, `ALTER` and `DROP` statements implicitly, so they cannot be rolled back.

### Nested transactions (savepoints)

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

- This also works on PostgreSQL, which otherwise refuses every statement in a transaction after one has failed.
- Savepoints nest to any depth, and the outer transaction still decides: if it rolls back, everything inside it is rolled back too.
- `bulk_create()` and `UnitOfWork.commit()` use a savepoint when they run inside a transaction, so a failure leaves no partial rows behind.
- Pass `savepoint=False` to join the outer transaction instead, which saves the `SAVEPOINT` and `RELEASE` statements; then the inner block's changes stay when its exception is caught.

### Concurrent tasks

Tasks started inside a transaction (for example with `asyncio.gather`) share it, and their nested blocks share its savepoints. If a nested block fails after another task wrote inside it, or while another task's nested block is still open, rolling back to the savepoint would undo that task's work too. LunarPhaseORM then rolls back the **whole** transaction and raises `RuntimeError` when the outer block ends, so no task's work is lost silently.

Only SQLite runs statements of several tasks on one connection; asyncpg and aiomysql allow one statement at a time per connection.

---

## The Unit of Work

```python
from lunarphase import UnitOfWork

async with UnitOfWork().begin() as uow:
    drafts = await Post.where(published=False).all()
    for post in drafts:
        post.published = True                  # no save(): tracked
    uow.register_new(Post(title="Hello", author_id=1))
# end of the block: one transaction with every change
```

Inside `async with UnitOfWork().begin():`

1. **Tracking:** objects returned by queries are tracked, and the changed ones are saved when the block ends.
2. **Identity map:** a row is always the same Python object ([below](#identity-map)).
3. **One commit:** every `INSERT`, `UPDATE` and `DELETE` runs in a single transaction when the block ends.

`UnitOfWork()` uses the default engine; `UnitOfWork(engine)` uses another one.

### Registering objects

Objects you did not load inside the block are not tracked. Register them:

| Method | On commit |
|---|---|
| `uow.register_new(obj)` | `INSERT` |
| `uow.register_dirty(obj)` | `UPDATE` of its changed columns (for objects loaded before the block) |
| `uow.register_deleted(obj)` | `DELETE` |

### Identity map

Inside the block, multiple queries fetching the same row return the exact same Python object:

```python
async with UnitOfWork().begin():
    user1 = await User.where(id=1).first()
    user2 = await User.where(User.name == user1.name).first()
    assert user1 is user2   # one object per row inside the Unit of Work
```

Outside a Unit of Work, every query returns new objects.

### Commits

`commit()` runs when the block exits normally. You can also call `await uow.commit()` yourself.

- **Atomic:** every `INSERT`, `UPDATE` and `DELETE` runs inside a single database transaction, in the order the objects were registered. If any statement fails:
    - the database transaction is rolled back, so no partial writes remain;
    - objects in memory are restored to their state before the commit (a new object's generated `id` goes back to `None`);
    - the registrations are kept, so you can fix the problem and call `commit()` again.
- **Batched:** consecutive changed objects of one model whose changes touch the same columns share one batched `UPDATE` (`executemany` on SQLite and PostgreSQL, `CASE` statements on MySQL). The order of the writes is kept, and only changed columns are sent. Objects of a model with save or update hooks, or with its own `save()`, are saved one by one so that those run. Changing a field of 1000 loaded rows and committing takes about 4 ms on SQLite, against about 33 ms with `save()` per object.
- **Free when empty:** a commit with nothing to write does not touch the database.
- **Still tracking:** objects stay tracked after a successful `commit()` (and after `rollback()`), so a change made later in the same block is written by the next `commit()` or when the block ends. Objects inserted by a commit are tracked from then on; deleted ones are not.

### Rollback

If an exception leaves the block, the Unit of Work rolls back, then lets the exception continue:

```python
try:
    async with UnitOfWork().begin():
        user = await User.where(id=1).first()
        user.name = "Changed"
        raise ValueError("invalid input")
except ValueError:
    pass

user.name   # the old name again: the change was reverted in memory too
```

Pending registrations are discarded, and unsaved changes on tracked objects are reverted (`obj.discard_changes()`).

### Writes that do not wait

`await obj.save()`, `await Model.create(...)`, `delete()` and `query.update()` / `.delete()` write **immediately**, also inside a Unit of Work, and a later error does not undo them. To make a new row part of the Unit of Work's single commit, use `uow.register_new(obj)` instead of `create()`; to make several immediate writes all-or-nothing, wrap them in `engine.transaction()`.

---

## In web applications

Web framework integrations give every HTTP request its own Unit of Work, committed before the response is sent and rolled back for error responses. See [Web frameworks](web-frameworks.md) for FastAPI, Starlette, Litestar and Sanic.
