# 10. Going to production

!!! abstract "In this chapter"

    - When to move from SQLite to PostgreSQL or MySQL
    - Keep the database address and password out of your code
    - Why migrations belong to one kind of database
    - Run migrations when you deploy, and the server without `--reload`
    - Size the connection pool, and what to switch off
    - A checklist before going live

---

**Production** is the copy of your application that real users use. Code and data mistakes there cost more than on your laptop, so this chapter is about doing the same things more carefully. You do not need a server to read it; the commands are the ones you would run on one.

## SQLite, PostgreSQL or MySQL?

| | SQLite | PostgreSQL / MySQL |
|---|---|---|
| Where the data lives | a file next to your app | a separate database server |
| Setting up | nothing to install | install or rent a server |
| Many visitors writing at once | one write at a time | many writes at once |
| Several app servers sharing the data | no, the file is on one machine | yes |
| Good for | learning, tests, small apps on one server | most web applications |

LunarPhaseORM gives the same results on all three. The blog of this tutorial was run on PostgreSQL 17 and MySQL 8.4 with the same code, and printed exactly the same output as on SQLite.

Install the driver for your database:

```bash
pip install "lunarphase-orm[postgres]"   # PostgreSQL, with asyncpg
pip install "lunarphase-orm[mysql]"      # MySQL, with aiomysql
```

## The database URL

| Database | URL |
|---|---|
| SQLite | `sqlite:///blog.db` (a file in the current folder), `sqlite:////var/data/blog.db` (an absolute path: four slashes) |
| PostgreSQL | `postgresql://user:password@host:5432/blog` |
| MySQL | `mysql://user:password@host:3306/blog` |

- `5432` and `3306` are the default ports; you can leave them out.
- If the password contains characters such as `@`, `:` or `/`, write them percent-encoded: `@` becomes `%40`. In Python, `urllib.parse.quote(password, safe="")` does it for you.

## Keep the URL out of your code

The URL contains the password, and code ends up in git repositories, logs and screenshots. Since chapter 8, `main.py` reads the URL from an environment variable:

```python
engine = create_engine(os.environ.get("LUNARPHASE_DATABASE_URL", "sqlite:///blog.db"))
```

On the server, set `LUNARPHASE_DATABASE_URL` to the production URL. The `lunarphase` command reads the same variable, so the app and its migrations always use the same database. How to set it depends on how you run the app: your hosting provider's settings page, `environment:` in Docker Compose, `Environment=` in a systemd service, and so on.

## Migrations belong to one kind of database

A generated migration contains SQL for the database it was generated against. Each database writes some things differently, starting with the automatic `id`:

| Database | The `id` column in a generated migration |
|---|---|
| SQLite | `id INTEGER PRIMARY KEY AUTOINCREMENT` |
| PostgreSQL | `id SERIAL PRIMARY KEY` |
| MySQL | `id INT AUTO_INCREMENT PRIMARY KEY` |

So the migrations you made on SQLite cannot run on PostgreSQL or MySQL (see [Common mistakes](#common-mistakes)). The rule: **develop on the same kind of database you use in production**, and generate migrations there.

On your laptop, Docker starts a PostgreSQL server in one command:

```bash
docker run --name blog-db -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=blog -p 5432:5432 -d postgres:17
```

For the tutorial blog, which has no real data yet, switching means generating the migrations again:

=== "macOS / Linux"

    ```bash
    export LUNARPHASE_DATABASE_URL=postgresql://postgres:secret@localhost/blog
    rm -r migrations
    lunarphase make:migration create_blog_tables
    lunarphase migrate
    lunarphase db:seed
    ```

=== "Windows (PowerShell)"

    ```powershell
    $env:LUNARPHASE_DATABASE_URL = "postgresql://postgres:secret@localhost/blog"
    Remove-Item -Recurse migrations
    lunarphase make:migration create_blog_tables
    lunarphase migrate
    lunarphase db:seed
    ```

!!! warning "Only while nothing is in production"

    Deleting migrations is fine before the first deployment. Afterwards, migrations that have run on the production database are history: never delete or edit them, add new ones.

## Deploying: migrate, then start

Every deployment follows the same order:

1. Install the new version of your code and its packages.
2. Run the new migrations: `lunarphase migrate`, with `LUNARPHASE_DATABASE_URL` set to the production database.
3. Start the application, or restart it.

`lunarphase migrate` only runs the migrations that have not run yet, so it is safe to run on every deployment. It exits with status `1` when a migration fails, so a deployment script can stop before starting the new code. Each migration runs in a transaction; on MySQL, statements such as `CREATE TABLE` cannot be rolled back, so check migrations on a copy of the data first.

!!! danger "Commands that delete data"

    `fresh`, `reset`, `refresh` and `rollback` drop tables or columns together with their data. They are for development. On production, fix mistakes with a new migration, and keep backups.

## Run the server

During development you ran `uvicorn main:app --reload`. On a server:

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 4
```

- No `--reload`: it watches files, which costs resources and is meant for development.
- `--host 0.0.0.0` accepts connections from other machines, not only from the server itself. Usually a web server or load balancer, such as Nginx, sits in front and handles HTTPS.
- `--workers 4` runs four copies of the application, so it can use four CPU cores.

## The connection pool

Opening a connection to PostgreSQL or MySQL takes time. LunarPhaseORM therefore keeps a **pool**: a few connections stay open and are lent to each query in turn, like a small team of phone operators instead of a new phone line for every call.

```python
engine = create_engine(
    os.environ["LUNARPHASE_DATABASE_URL"],
    pool_size=10,         # at most 10 connections per worker
    pool_recycle=1800,    # renew connections after 30 minutes (see below)
    connect_timeout=5,    # give up on a new connection after 5 seconds
)
```

The defaults are fine to start with. Two things to know:

- **Every worker has its own pool.** With `--workers 4` and `pool_size=10`, the app can open up to 40 connections. Databases have a limit, 100 by default on PostgreSQL and 151 on MySQL, shared with every other program using them. Keep `workers × pool_size` well below it.
- **MySQL closes idle connections** after `wait_timeout` (8 hours by default, often less with hosting providers). Set `pool_recycle` below that, so the pool replaces connections before MySQL drops them.

SQLite has no server and uses one connection, so these options are accepted and ignored there; the same code works in tests. All options are in [Connection Pools](../getting-started.md#connection-pools).

## Switch off `echo`

`echo=True` prints every statement **with its values**: email addresses, names, sometimes passwords or tokens. Leave it off in production. LunarPhaseORM still logs problems through Python's `logging` module, on the `lunarphase` logger; configure logging in your app so warnings end up in your logs.

## When you grow: read replicas

Large applications often add **replicas**: copies of the database that follow the main one and answer reads. LunarPhaseORM sends reads to them and everything else to the main database:

```python
engine = create_engine(
    os.environ["LUNARPHASE_DATABASE_URL"],
    replicas=[os.environ["REPLICA_URL"]],
)
```

You do not need this to start. See [Read Replicas](../getting-started.md#read-replicas) when the time comes.

## Checklist

- [ ] The database URL comes from an environment variable, not from the code.
- [ ] Development uses the same kind of database as production, and migrations are generated there.
- [ ] Every migration was read before it was committed.
- [ ] Deployments run `lunarphase migrate` before starting the new code.
- [ ] Backups run automatically, and you have tried restoring one.
- [ ] `echo` is off.
- [ ] `workers × pool_size` is well below the database's connection limit.
- [ ] Nobody runs `fresh`, `reset`, `refresh` or `rollback` on production.

## Common mistakes

??? failure "`PostgresSyntaxError: syntax error at or near "AUTOINCREMENT"` (or MySQL error 1064 near `AUTOINCREMENT`)"

    The migrations were generated on SQLite, and now run on PostgreSQL or MySQL. Generate migrations on the database you deploy to (see [above](#migrations-belong-to-one-kind-of-database)).

??? failure "`InvalidPasswordError: password authentication failed for user "postgres"`"

    The user name or password in the URL is wrong. If the password contains special characters, percent-encode them.

??? failure "`ConnectionRefusedError: ... Connect call failed`"

    Nothing answers at that host and port: the database server is not running, the port is wrong, or a firewall blocks it. With Docker, check that the container runs (`docker ps`) and that `-p` published the port.

??? failure "`sorry, too many clients already` (PostgreSQL) or `Too many connections` (MySQL)"

    The app, together with every other program, opened more connections than the database allows. Lower `pool_size` or the number of workers, or raise the database's limit.

??? failure "`MySQL server has gone away` or `Lost connection to MySQL server` after a quiet period"

    MySQL closed connections that were idle longer than its `wait_timeout`. Set `pool_recycle` to a lower number of seconds.

## Coming from another framework?

??? tip "Coming from Laravel?"

    - The `DB_*` settings in `.env` become one URL in `LUNARPHASE_DATABASE_URL`.
    - `php artisan migrate --force` in a deployment script becomes `lunarphase migrate`. It never asks for confirmation; `fresh` without `--force` does.
    - PHP-FPM workers each use their own database connection; here each Uvicorn worker has its own pool.

??? tip "Coming from Django or SQLAlchemy?"

    - **Django:** the URL replaces `DATABASES` (like `dj-database-url`), `lunarphase migrate` replaces `manage.py migrate` in deployments, and `--workers` plays the role of Gunicorn's.
    - **SQLAlchemy:** `pool_size` and `pool_recycle` mean the same as in `create_engine()`. There is no `max_overflow`: `pool_size` is the maximum.

---

**Summary:** you learned when to choose PostgreSQL or MySQL, how to keep the URL in an environment variable, why migrations are generated on the database you deploy to, the order of a deployment, how to run Uvicorn on a server, how big the connection pool should be, what to switch off, and what to check before going live.

**That is the end of the tutorial.** You have built a blog with models, migrations, relations, transactions, a tested web API and a production plan. From here:

- [How it works](../concepts/how-it-works.md) explains what happens inside LunarPhaseORM.
- The [Glossary](../concepts/glossary.md) lists the terms used in these docs.
- The guides and reference cover every feature in detail: [Query Builder](../query-builder.md), [Relations](../relations-and-batching.md), [Unit of Work](../unit-of-work.md), [Migrations & CLI](../migrations-cli.md), [Web Frameworks](../web-frameworks.md) and [Database Differences](../database-differences.md).
