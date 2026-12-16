# FAQ and troubleshooting

Answers to common questions, then the error messages people meet most often, with their cause and fix. Use your browser's search (++ctrl+f++ or ++cmd+f++) with a few words of your error.

---

## Questions

??? question "Which Python versions and databases are supported?"

    Python 3.9 or newer, with SQLite, PostgreSQL and MySQL 8. The test suite runs on SQLite, PostgreSQL 17 and MySQL 8.4. `INTERSECT` and `EXCEPT` need MySQL 8.0.31 or newer, and removing a column on SQLite needs SQLite 3.35 or newer. MariaDB has not been tested yet.

??? question "Is there a synchronous API?"

    No. Every database call is awaited. In a script, put your code in `async def main()` and run `asyncio.run(main())` ([chapter 1](tutorial/01-first-program.md)). In Jupyter and IPython, you can `await` directly in a cell: `posts = await Post.all()`.

??? question "Do I need Rust installed?"

    No. The package on PyPI includes the compiled extension for common platforms, and everything also has a pure-Python implementation. Set `LUNARPHASE_DISABLE_RUST=1` to use Python only.

??? question "How do I see the SQL LunarPhaseORM runs?"

    `create_engine(url, echo=True)`, or `engine.echo = True` for part of a program. The statements go to the `lunarphase.sql` logger ([Seeing the SQL](getting-started.md#seeing-the-sql)).

??? question "How do I create tables without migrations, in a script or a notebook?"

    Migrations are the supported way. For a throwaway database, you can run the SQL that `make:migration` would generate:

    ```python
    from lunarphase.migrations.diff import MigrationDiff

    for sql in (await MigrationDiff.generate_diff([Author, Post]))[0]:
        await engine.execute(sql)
    ```

    This is an internal API and may change.

??? question "Can I use LunarPhaseORM with an existing database?"

    Yes. Write models whose `__tablename__` and field names match the existing tables and columns. Then run `lunarphase make:migration check` and **read** the result before migrating:

    - a column of the table that your model does not declare becomes `DROP COLUMN`, which deletes its data: add the field to the model, or delete that line from the migration;
    - tables without a model are left alone.

??? question "Can I write my own SQL?"

    Yes: `await engine.fetch_all(sql, params)` returns dictionaries, `await Post.raw(sql, params)` returns model objects, and `Raw(sql, *params)` puts SQL inside a `where()`. Write `?` placeholders and pass values as parameters ([Run SQL yourself](getting-started.md#run-sql-yourself)).

??? question "How do I store money?"

    There is no `DecimalField` yet, and floats cannot hold amounts exactly. Store an integer number of cents (`price_cents = IntegerField()`) and convert when you display it.

??? question "How do I handle time zones?"

    Store naive UTC datetimes: `datetime.now(timezone.utc).replace(tzinfo=None)`, and convert to the user's time zone when you display them. `DateTimeField` does not convert values with a time zone, so mixing them with naive values compares wrongly on SQLite.

??? question "Why doesn't a relation show a row I just added?"

    Relations loaded by sibling loading or `with_relations()` are kept on the objects. Call `obj.clear_relation_cache("posts")`, or load the object again ([Caching and refreshing](relations-and-batching.md#caching-and-refreshing)).

??? question "Why did my change inside a Unit of Work or a request stay saved after an error?"

    `save()`, `create()`, `delete()` and `query.update()` write immediately, also inside a Unit of Work. Only changes to tracked objects and registered objects wait for the commit. Use `uow.register_new(obj)` instead of `create()`, or `engine.transaction()` around several writes ([Writes that do not wait](unit-of-work.md#writes-that-do-not-wait)).

??? question "How do I page through a very large table efficiently?"

    `paginate()` uses `OFFSET`, which gets slower for pages far from the start. For large tables, continue after the last row you saw:

    ```python
    page = await Post.where(Post.id > last_id).order_by("id").limit(100).all()
    last_id = page[-1].id if page else last_id
    ```

??? question "Is LunarPhaseORM ready for production?"

    Version 1.0 is the first stable release. It follows semantic versioning: breaking changes only come with a new major version, and the [changelog](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/CHANGELOG.md) lists them with upgrade steps. The test suite runs on all three databases on every change. Pin the major version in your requirements (`lunarphase-orm>=1,<2`), and read the changelog before upgrading. [Chapter 10](tutorial/10-production.md) has a checklist for going live.

??? question "Is it fast?"

    A benchmark against SQLAlchemy and Tortoise ORM runs on every change; the results and the method are in [BENCHMARK.md](https://github.com/LunarPy-Labs/LunarPhaseORM/blob/main/BENCHMARK.md).

---

## Error messages

### Async and setup

??? failure "`RuntimeWarning: coroutine '...' was never awaited`, or `'coroutine' object has no attribute ...`"

    A database call or a relation was used without `await`. Add `await`: `posts = await author.posts`. ([Chapter 1](tutorial/01-first-program.md#common-mistakes))

??? failure "`SyntaxError: 'await' outside function` / `outside async function`"

    `await` was used outside an `async def` function. Move the code into `async def main()` and run `asyncio.run(main())`.

??? failure "`RuntimeError: No database engine configured`"

    A query ran before `create_engine()` was called. Create the engine at the start of the program, or at application startup.

??? failure "`ImportError: asyncpg is required for PostgreSQL support` (or `aiomysql is required for MySQL support`)"

    The driver is not installed: `pip install "lunarphase-orm[postgres]"` or `pip install "lunarphase-orm[mysql]"`.

### Models and queries

??? failure "`TypeError: Post() got unexpected field(s): ...`"

    A keyword argument is not a field of the model. Check its spelling against the model.

??? failure "`TypeError: Expected a condition such as User.age > 18, got False`"

    `where()` received a plain `True` or `False`: the condition used `is` (`Post.published is True`) or an object instead of the class (`post.published == True`). Write `Post.published == True`. ([Chapter 4](tutorial/04-finding-data.md#common-mistakes))

??? failure "`TypeError: SQL conditions have no truth value. Combine them with & (and), | (or) and ~ (not)`"

    Python's `and`, `or` and `not` were used on conditions. Use `&`, `|` and `~`, with parentheses around each comparison: `(Post.views > 10) | (Post.published == True)`, or `or_(...)`.

??? failure "`ValueError: Post has no relation named '...'`"

    `with_relations()` got a name that is not a relation attribute of the model. Check the spelling, and for nested relations, every part of the dotted name.

??? failure "`NameError: name 'Post' is not defined` in a model"

    A relation or foreign key names a class defined further down. Write `lambda: Post` instead of `Post`. ([Chapter 5](tutorial/05-relations.md#common-mistakes))

??? failure "`AttributeError: 'NoneType' object has no attribute ...`"

    `first()` found nothing and returned `None`. Check for `None` before using the result.

### Database errors

??? failure "`no such table: ...` (SQLite) / `relation "..." does not exist` (PostgreSQL) / `Table '...' doesn't exist` (MySQL)"

    The migrations have not run on this database, or the program uses another database URL than the `lunarphase` command. Run `lunarphase migrate` with the same URL.

??? failure "`table posts has no column named ...` / `no such column`"

    The model has a field the table does not have yet. Run `lunarphase make:migration ...` and `lunarphase migrate`. ([Chapter 6](tutorial/06-changing-models.md#common-mistakes))

??? failure "`UNIQUE constraint failed` / `duplicate key value violates unique constraint` / `Duplicate entry`"

    A row with that value already exists in a `unique` column. Load the existing row instead of creating it again, or use another value.

??? failure "`FOREIGN KEY constraint failed` / `violates foreign key constraint` / `Cannot add or update a child row`"

    A foreign key points at a row that does not exist, or a delete was refused because other rows still point at the row (`on_delete="RESTRICT"`). Create the parent first, or choose another `on_delete`.

??? failure "`NOT NULL constraint failed` / `null value in column ... violates not-null constraint` / `Column ... cannot be null`"

    A required field (`nullable=False`) had no value. Pass a value, or give the field a `default`.

### Migrations

??? failure "`error: ModuleNotFoundError: No module named 'models'` from `lunarphase`"

    The command could not import your models. Run it in the project folder, and check `LUNARPHASE_MODELS` or `--models`. ([Chapter 2](tutorial/02-models-and-migrations.md#common-mistakes))

??? failure "`syntax error at or near "AUTOINCREMENT"` (PostgreSQL) or error 1064 near `AUTOINCREMENT` (MySQL)"

    The migrations were generated on SQLite. Generate migrations on the kind of database you deploy to. ([Chapter 10](tutorial/10-production.md#migrations-belong-to-one-kind-of-database))

??? failure "`OperationalError: near "DROP": syntax error` on SQLite"

    The migration drops a column, which needs SQLite 3.35 or newer. Check the version with `python -c "import sqlite3; print(sqlite3.sqlite_version)"` and use a newer Python. The failed migration changed nothing.

??? failure "A migration would drop a column I renamed"

    Renaming a field looks like a removed field plus a new one. Edit the migration to `ALTER TABLE ... RENAME COLUMN ...` instead ([Generating a migration](migrations-cli.md#generating-a-migration)).

### Connections

??? failure "`password authentication failed` / `Access denied for user`"

    The user or password in the URL is wrong. Percent-encode special characters in the password.

??? failure "`ConnectionRefusedError: ... Connect call failed`"

    No database server answers at that host and port. Check that it runs and that the port is right.

??? failure "`sorry, too many clients already` / `Too many connections`"

    More connections than the database allows. Lower `pool_size` or the number of workers. ([Chapter 10](tutorial/10-production.md#the-connection-pool))

??? failure "`MySQL server has gone away` / `Lost connection to MySQL server`"

    MySQL closed an idle connection. Set `pool_recycle` below the server's `wait_timeout`.

??? failure "`DuplicatePreparedStatementError` / `prepared statement "..." does not exist` with PgBouncer"

    PgBouncer or a cloud pooler in transaction mode conflicts with asyncpg's statement cache. Use `create_engine(url, connect_args={"statement_cache_size": 0})` ([Connection pools](getting-started.md#connection-pools)).

### Transactions

??? failure "`RuntimeError` when a transaction with concurrent tasks ends"

    A nested block failed while another task had written inside it, so rolling back only that block would have undone the other task's work. The whole transaction was rolled back. Avoid sharing one transaction between tasks that each open nested blocks ([Concurrent tasks](unit-of-work.md#concurrent-tasks)).

??? failure "My changes were saved although an exception happened"

    The exception was caught inside `async with engine.transaction():`, so the block ended normally and committed. Catch it outside the block. ([Chapter 7](tutorial/07-transactions.md#common-mistakes))
