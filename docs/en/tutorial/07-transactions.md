# 7. Transactions

!!! abstract "In this chapter"

    - Why several changes sometimes have to succeed or fail together
    - Group statements into a transaction with `engine.transaction()`
    - Let a **Unit of Work** collect and save your changes for you
    - What happens to your objects when something goes wrong

---

## The problem: half-finished changes

Linus is leaving the blog, and his posts go to Grace. That takes two steps:

1. give Linus's posts to Grace;
2. delete Linus.

Now imagine the server crashes between step 1 and step 2. The posts have moved, but Linus is still there: the data is half-finished. With other tasks, it can be worse: money taken from one account and never added to the other.

A **transaction** solves this. The database treats a group of statements as one unit: either **all** of them are saved (**commit**), or **none** of them (**rollback**). If anything fails in the middle, the database undoes the statements that already ran.

The program of this chapter is `transactions.py`. Start from an empty database with `lunarphase fresh --force`. The whole file is at the [end of this chapter](#the-whole-program).

## `engine.transaction()`

```python
--8<-- "docs_src/tutorial/blog/transactions.py:hand_over"
```

Every statement inside `async with engine.transaction():` belongs to one transaction.

- When the block finishes normally, LunarPhaseORM **commits**.
- When an exception leaves the block, it **rolls back**, then lets the exception continue, so your program still sees the error.

`fail=True` lets us simulate the crash.

### When it fails

```python
--8<-- "docs_src/tutorial/blog/transactions.py:failed"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt:1:7"
```

Read the SQL from top to bottom:

1. `BEGIN` starts the transaction.
2. The `UPDATE` moves the two posts.
3. The error happens before the delete.
4. `ROLLBACK` undoes the `UPDATE`.

Afterwards, Linus still has his two posts and all three authors exist: as if nothing had happened.

### When it succeeds

```python
--8<-- "docs_src/tutorial/blog/transactions.py:succeeded"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt:8:10"
```

Both steps ran and were committed together.

!!! tip "Transactions inside transactions"

    A `transaction()` inside another one becomes a **savepoint**: if the inner block fails, only its own changes are undone, and the outer transaction can continue. See [Nested Transactions](../unit-of-work.md#nested-transactions-savepoints).

## The Unit of Work: saving for you

So far you saved each object yourself with `await obj.save()`. A **Unit of Work** does that for you: it watches the objects you load, and when the block ends, it saves every change in one transaction.

```python
--8<-- "docs_src/tutorial/blog/transactions.py:uow"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt:11:15"
```

- Inside `async with UnitOfWork().begin():`, objects returned by queries are **tracked**.
- The loop changes `published` on two posts and never calls `save()`.
- When the block ends, the Unit of Work finds the changed objects and writes them between `BEGIN` and `COMMIT`.
- The two posts changed the same column, so they were sent together as one statement with two sets of values (`-- 2 parameter sets`), which is faster than two separate `UPDATE`s.

### One object per row

```python
--8<-- "docs_src/tutorial/blog/transactions.py:identity"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt:16:16"
```

Inside a Unit of Work, the same row always gives you the **same** Python object, however you find it. A change made through one variable is therefore visible through the other. This is called the **identity map**. Outside a Unit of Work, every query builds new objects.

### When something goes wrong

```python
--8<-- "docs_src/tutorial/blog/transactions.py:rollback"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt:17:19"
```

An exception left the block, so nothing was saved, and the Unit of Work also **restored the objects**: `post.title` is back to its old value in your program, not only in the database. Your objects never claim something the database does not contain.

!!! note "`create()` and `save()` do not wait"

    Inside a Unit of Work, `await Post.create(...)` and `await post.save()` still write immediately, and a later error does not undo them. To add a new row together with the other changes at the end of the block, register it: `uow.register_new(Post(...))` (see [Common mistakes](#common-mistakes)).

## Which one should I use?

| You want to | Use |
|---|---|
| save one object | `await obj.save()` |
| run several statements that must succeed or fail together | `async with engine.transaction():` |
| load objects, change them, and have every change saved together | `async with UnitOfWork().begin():` |
| handle a web request | the web integration, which opens a Unit of Work per request ([next chapter](08-web-api.md)) |

## The whole program

??? example "transactions.py"

    ```python title="transactions.py"
    --8<-- "docs_src/tutorial/blog/transactions.py"
    ```

```bash
lunarphase fresh --force
python transactions.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/transactions.txt"
```

## Common mistakes

??? failure "I caught the exception inside the transaction, and the changes were saved anyway"

    ```python
    async with engine.transaction():
        try:
            await step_one()
            await step_two()
        except Exception:
            print("failed")   # the block ends normally: COMMIT
    ```

    The transaction only rolls back when an exception **leaves** the block. Put the `try` around the `async with`, as `transactions.py` does, or re-raise the exception with `raise`.

??? failure "Changes made inside `UnitOfWork().begin()` were not saved"

    Only objects loaded **inside** the block are tracked. An object loaded before the block, or created with `Post(...)`, is not; register it with `uow.register_dirty(obj)` or `uow.register_new(obj)`:

    ```python
    async with UnitOfWork().begin() as uow:
        uow.register_new(Post(title="Draft", author_id=1))
    ```

??? failure "A slow program inside a transaction blocks others"

    A transaction holds locks in the database until it ends. Keep it short: do slow work, such as calling other web services, before or after it.

## Coming from another framework?

??? tip "Coming from Laravel?"

    - `DB::transaction(function () { ... })` is `async with engine.transaction(): ...`. Both commit at the end and roll back on an exception.
    - Eloquent has no Unit of Work: every change needs `save()`. `UnitOfWork().begin()` is the extra option of saving every tracked change at once.

??? tip "Coming from Django or SQLAlchemy?"

    - **Django:** `transaction.atomic()` is `engine.transaction()`, including nested blocks becoming savepoints.
    - **SQLAlchemy:** the Unit of Work works like a `Session` used with `session.begin()`: loaded objects are tracked and flushed on commit, and the identity map gives one object per row. The difference is that outside a Unit of Work, LunarPhaseORM objects can still save themselves with `await obj.save()`.

---

**Summary:** you grouped statements into a transaction that commits or rolls back as a whole, watched a failure roll back with `engine.echo`, let a Unit of Work track and save changes in one batched transaction, saw the identity map give one object per row, and saw a failed Unit of Work restore your objects.

**Next:** [8. A web API with FastAPI](08-web-api.md), where all of this comes together.
