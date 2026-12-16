# 1. Your first program

!!! abstract "In this chapter"

    - Create a project folder with its own virtual environment
    - Install LunarPhaseORM
    - Connect to a database and run your first query
    - Understand what `async` and `await` do

---

## Create a project folder

Make a folder for the blog and a **virtual environment** inside it. A virtual environment is a private set of installed packages for one project, so packages you install for this tutorial do not mix with other projects.

=== "macOS / Linux"

    ```bash
    mkdir blog
    cd blog
    python3 -m venv .venv
    source .venv/bin/activate
    ```

=== "Windows (PowerShell)"

    ```powershell
    mkdir blog
    cd blog
    py -m venv .venv
    .venv\Scripts\Activate.ps1
    ```

    If PowerShell says that running scripts is disabled, allow it once for your user with `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then activate again.

Your prompt now starts with `(.venv)`. That means the virtual environment is active. When you open a new terminal later, `cd` into the folder and run the activate line again.

## Install LunarPhaseORM

```bash
pip install lunarphase-orm
```

This also installs support for **SQLite**, a database that lives in a single file on your disk. There is no server to install or start, which makes it ideal for learning. The same code works on PostgreSQL and MySQL later: only the connection address changes.

## Write your first program

Create a file called `hello.py` in the `blog` folder:

```python title="hello.py"
--8<-- "docs_src/tutorial/blog/hello.py"
```

Run it:

```bash
python hello.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/hello.txt"
```

Your program created a database file, `blog.db`, sent it a question in SQL, and printed the answer.

## What just happened?

Let's go through it line by line.

`import asyncio`
:   Python's built-in library for running `async` code. More about that [below](#why-async-and-await).

`async def main():`
:   Defines the function that holds our program. `async` marks it as a function that may wait for slow things, such as the database.

`async with create_engine("sqlite:///blog.db") as engine:`
:   Opens a connection to the database and closes it when the indented block ends.

    - The text `"sqlite:///blog.db"` is the database **URL**: which kind of database (`sqlite`) and where it is (the file `blog.db`, created if it does not exist).
    - The **engine** is the object that talks to the database. `create_engine()` also makes it the default engine, so the models you write in the next chapter find it on their own.

`rows = await engine.fetch_all("SELECT 'Hello from the database!' AS greeting")`
:   Sends one SQL statement and waits for the result.

    - `fetch_all()` returns a list of rows, and each row is a dictionary from column name to value. That is why the first line of output is `[{'greeting': 'Hello from the database!'}]`.
    - `rows[0]["greeting"]` takes the first row, then its `greeting` column.

    You will rarely write SQL like this. From the next chapter on, LunarPhaseORM writes it for you.

`asyncio.run(main())`
:   Starts `main()` and runs it until it finishes. Every program in this tutorial ends with this line.

## Why async and await?

Talking to a database takes time. Your program sends a question, and the answer arrives a moment later: often less than a millisecond on your laptop, a few milliseconds over a network.

Think of a waiter in a busy restaurant. After passing an order to the kitchen, a good waiter does not stand at the kitchen door until the dish is ready; they take orders from other tables in the meantime. `await` is that moment: *"this will take a while; do something else until the answer is here."*

In a short script there is nothing else to do, so `await` simply waits. In a web application that serves many visitors at once, it lets one program handle all of them while each one waits for the database. That is why modern Python web frameworks, and LunarPhaseORM, are async.

Three rules are enough for this tutorial:

1. Put `await` in front of every database call: `await engine.fetch_all(...)`, and later `await Author.create(...)`, `await post.save()`.
2. `await` only works inside a function defined with `async def`.
3. Start the program with `asyncio.run(main())`. (Web frameworks do this for you.)

## Common mistakes

??? failure "`RuntimeWarning: coroutine '...' was never awaited`"

    You called a database method without `await`:

    ```python
    rows = engine.fetch_all("SELECT 1")   # missing await
    ```

    Without `await`, Python does not run the call. It gives you a *coroutine*, a promise of a result that never gets collected. Depending on what you do next, you see `<coroutine object ...>` printed, an error such as `AttributeError: 'coroutine' object has no attribute 'name'`, and this warning at the end. Add `await`.

??? failure "`SyntaxError: 'await' outside function`"

    `await` was used at the top level of the file (`'await' outside function`) or inside a normal `def` function (`'await' outside async function`). Move the code into `async def main():` and run it with `asyncio.run(main())`.

??? failure "`RuntimeError: No database engine configured`"

    ```text
    RuntimeError: No database engine configured. Call lunarphase.create_engine(url) (or set_engine(engine)) before running queries.
    ```

    A query ran before `create_engine()` was called. Create the engine first, at the start of `main()`.

## Coming from another framework?

??? tip "Coming from Laravel?"

    - Laravel reads the database settings from `.env` and `config/database.php`. In LunarPhaseORM you call `create_engine(url)` once when the program starts; in a web application, during the app's startup.
    - PHP runs one request per process and waits for the database without saying so. Python runs many requests in one process, so every database call is written with `await`.

??? tip "Coming from Django or SQLAlchemy?"

    - **Django** configures the database in `settings.DATABASES`. Here, `create_engine(url)` plays that role, and models use the default engine without further setup.
    - **SQLAlchemy** uses `create_async_engine()` plus an `AsyncSession` that you pass around. LunarPhaseORM has no session to pass: `create_engine()` sets the default engine, and objects save themselves with `await obj.save()`. A Unit of Work is available when you want to group changes.

---

**Summary:** you created a project, installed LunarPhaseORM, connected to a SQLite database and ran a query with `await`.

**Next:** [2. Models and migrations](02-models-and-migrations.md), where you describe the blog's tables as Python classes.
