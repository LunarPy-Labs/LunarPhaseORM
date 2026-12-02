"""Compare LunarPhaseORM with other async ORMs on the same workloads.

    pip install -r benchmarks/requirements-compare.txt
    python benchmarks/compare_orms.py                    # Markdown table
    python benchmarks/compare_orms.py --json-out r.json  # also save the numbers

Method:
- Every ORM uses SQLite in memory through aiosqlite, so the numbers compare the
  work each ORM does on top of the same driver. "aiosqlite (no ORM)" runs the
  same statements by hand and shows that floor.
- Each ORM runs in its own subprocess. Each repeat starts from a new, empty
  database; a workload's time is the median over the repeats.
- Every ORM is used the way its documentation shows (see the comments in each
  runner), for example SQLAlchemy with ``AsyncSession(expire_on_commit=False)``
  and ``selectinload``, and Tortoise with ``prefetch_related``.
- ORMs that are not installed are reported as skipped.
"""
import argparse
import asyncio
import json
import os
import platform
import statistics
import subprocess
import sys
import time
import types
from typing import Any, Callable, Dict, List

WORKLOADS = {
    "insert": "Insert {rows} rows one by one, in one transaction",
    "bulk_insert": "Insert {rows} rows with one bulk call",
    "select_all": "Load {rows} rows as objects",
    "get_by_pk": "Fetch {lookups} rows by primary key, one query each",
    "update_each": "Change one field of {rows} loaded rows, save each one, in one transaction",
    "update_batch": "Change one field of {rows} loaded rows, save them together",
    "relations": "Load {authors} authors with their {posts} posts",
}
ORMS = ["aiosqlite", "lunarphase", "sqlalchemy", "tortoise"]


class Timer:
    def __init__(self) -> None:
        self.results: Dict[str, float] = {}

    def measure(self, name: str) -> "_Measure":
        return _Measure(self, name)


class _Measure:
    def __init__(self, timer: Timer, name: str):
        self.timer, self.name = timer, name

    def __enter__(self) -> None:
        self.start = time.perf_counter()

    def __exit__(self, *exc: Any) -> None:
        self.timer.results[self.name] = time.perf_counter() - self.start


def item_values(i: int) -> Dict[str, Any]:
    return {"name": f"item {i}", "qty": i, "price": i * 1.5, "active": i % 2 == 0}


# ---------------------------------------------------------------------------
# aiosqlite, no ORM: the floor
# ---------------------------------------------------------------------------

SCHEMA = [
    "CREATE TABLE bench_items (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(255), qty INTEGER, "
    "price REAL, active BOOLEAN)",
    "CREATE TABLE bench_bulk (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(255), qty INTEGER, "
    "price REAL, active BOOLEAN)",
    "CREATE TABLE bench_authors (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(255))",
    "CREATE TABLE bench_posts (id INTEGER PRIMARY KEY AUTOINCREMENT, author_id INTEGER REFERENCES bench_authors (id), "
    "title VARCHAR(255))",
]


async def run_aiosqlite(sizes: Dict[str, int]) -> Dict[str, float]:
    import aiosqlite

    timer = Timer()
    rows, lookups, authors, posts = sizes["rows"], sizes["lookups"], sizes["authors"], sizes["posts"]
    insert = "INSERT INTO {} (name, qty, price, active) VALUES (?, ?, ?, ?)"
    async with aiosqlite.connect(":memory:", isolation_level=None) as db:
        for sql in SCHEMA:
            await db.execute(sql)
        with timer.measure("insert"):
            await db.execute("BEGIN")
            for i in range(rows):
                await db.execute(insert.format("bench_items"), tuple(item_values(i).values()))
            await db.execute("COMMIT")
        with timer.measure("bulk_insert"):
            await db.execute("BEGIN")
            await db.executemany(insert.format("bench_bulk"), [tuple(item_values(i).values()) for i in range(rows)])
            await db.execute("COMMIT")
        with timer.measure("select_all"):
            loaded = list(await db.execute_fetchall("SELECT * FROM bench_items"))
        with timer.measure("get_by_pk"):
            for i in range(1, lookups + 1):
                await db.execute_fetchall("SELECT * FROM bench_items WHERE id = ?", (i,))
        with timer.measure("update_each"):
            await db.execute("BEGIN")
            for row in loaded:
                await db.execute("UPDATE bench_items SET qty = ? WHERE id = ?", (row[2] + 1, row[0]))
            await db.execute("COMMIT")
        with timer.measure("update_batch"):
            await db.execute("BEGIN")
            await db.executemany("UPDATE bench_items SET qty = ? WHERE id = ?", [(row[2] + 2, row[0]) for row in loaded])
            await db.execute("COMMIT")
        await db.executemany("INSERT INTO bench_authors (name) VALUES (?)", [(f"author {a}",) for a in range(authors)])
        await db.executemany("INSERT INTO bench_posts (author_id, title) VALUES (?, ?)",
                             [(a + 1, f"post {p}") for a in range(authors) for p in range(posts)])
        with timer.measure("relations"):
            author_rows = list(await db.execute_fetchall("SELECT * FROM bench_authors"))
            ids = [row[0] for row in author_rows]
            placeholders = ", ".join("?" * len(ids))
            by_author: Dict[int, List[Any]] = {i: [] for i in ids}
            for post in await db.execute_fetchall(
                    f"SELECT * FROM bench_posts WHERE author_id IN ({placeholders})", ids):
                by_author[post[1]].append(post)
        assert sum(len(p) for p in by_author.values()) == authors * posts
    return timer.results


# ---------------------------------------------------------------------------
# LunarPhaseORM
# ---------------------------------------------------------------------------

def lunarphase_models() -> types.SimpleNamespace:
    from lunarphase import BooleanField, FloatField, ForeignKeyField, HasMany, IntegerField, Model, StringField

    class Item(Model):
        __tablename__ = "bench_items"
        name = StringField()
        qty = IntegerField()
        price = FloatField()
        active = BooleanField()

    class BulkItem(Item):
        __tablename__ = "bench_bulk"

    class Author(Model):
        __tablename__ = "bench_authors"
        name = StringField()
        posts = HasMany(lambda: Post)

    class Post(Model):
        __tablename__ = "bench_posts"
        author_id = ForeignKeyField(Author)
        title = StringField()

    return types.SimpleNamespace(Item=Item, BulkItem=BulkItem, Author=Author, Post=Post)


async def run_lunarphase(sizes: Dict[str, int], models: types.SimpleNamespace) -> Dict[str, float]:
    from lunarphase import UnitOfWork, create_engine
    from lunarphase.migrations.diff import MigrationDiff

    Item, BulkItem, Author, Post = models.Item, models.BulkItem, models.Author, models.Post
    timer = Timer()
    rows, lookups, authors, posts = sizes["rows"], sizes["lookups"], sizes["authors"], sizes["posts"]
    engine = create_engine("sqlite:///:memory:")
    for sql in (await MigrationDiff.generate_diff([Item, BulkItem, Author, Post]))[0]:
        await engine.execute(sql)

    with timer.measure("insert"):
        async with engine.transaction():
            for i in range(rows):
                await Item.create(**item_values(i))
    with timer.measure("bulk_insert"):
        await BulkItem.bulk_create([item_values(i) for i in range(rows)])
    with timer.measure("select_all"):
        loaded = await Item.all()
    with timer.measure("get_by_pk"):
        for i in range(1, lookups + 1):
            await Item.where(id=i).first()
    with timer.measure("update_each"):
        async with engine.transaction():
            for item in loaded:
                item.qty += 1
                await item.save()  # UPDATE of the changed column only
    async with UnitOfWork().begin() as uow:
        tracked = await Item.all()
        with timer.measure("update_batch"):
            for item in tracked:
                item.qty += 1
            await uow.commit()  # batched UPDATEs (Item.bulk_update(tracked) does the same)
    await Author.bulk_create([{"name": f"author {a}"} for a in range(authors)])
    await Post.bulk_create([{"author_id": a + 1, "title": f"post {p}"} for a in range(authors) for p in range(posts)])
    with timer.measure("relations"):
        loaded_authors = await Author.with_relations("posts").all()
        total = 0
        for author in loaded_authors:
            total += len(await author.posts)  # from memory
    assert total == authors * posts
    await engine.disconnect()
    return timer.results


# ---------------------------------------------------------------------------
# SQLAlchemy 2 (asyncio)
# ---------------------------------------------------------------------------

def sqlalchemy_models() -> types.SimpleNamespace:
    from typing import List as TList

    from sqlalchemy import ForeignKey, String
    from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

    class Base(DeclarativeBase):
        pass

    class Item(Base):
        __tablename__ = "bench_items"
        id: Mapped[int] = mapped_column(primary_key=True)
        name: Mapped[str] = mapped_column(String(255))
        qty: Mapped[int]
        price: Mapped[float]
        active: Mapped[bool]

    class BulkItem(Base):
        __tablename__ = "bench_bulk"
        id: Mapped[int] = mapped_column(primary_key=True)
        name: Mapped[str] = mapped_column(String(255))
        qty: Mapped[int]
        price: Mapped[float]
        active: Mapped[bool]

    class Author(Base):
        __tablename__ = "bench_authors"
        id: Mapped[int] = mapped_column(primary_key=True)
        name: Mapped[str] = mapped_column(String(255))
        posts: Mapped[TList["Post"]] = relationship(back_populates="author")

    class Post(Base):
        __tablename__ = "bench_posts"
        id: Mapped[int] = mapped_column(primary_key=True)
        author_id: Mapped[int] = mapped_column(ForeignKey("bench_authors.id"))
        title: Mapped[str] = mapped_column(String(255))
        author: Mapped[Author] = relationship(back_populates="posts")

    return types.SimpleNamespace(Base=Base, Item=Item, BulkItem=BulkItem, Author=Author, Post=Post)


async def run_sqlalchemy(sizes: Dict[str, int], models: types.SimpleNamespace) -> Dict[str, float]:
    from sqlalchemy import insert, select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.orm import selectinload
    from sqlalchemy.pool import StaticPool

    Item, BulkItem, Author, Post = models.Item, models.BulkItem, models.Author, models.Post
    timer = Timer()
    rows, lookups, authors, posts = sizes["rows"], sizes["lookups"], sizes["authors"], sizes["posts"]
    # One shared connection, as an in-memory database needs.
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)  # recommended for asyncio

    with timer.measure("insert"):
        async with Session() as session, session.begin():
            for i in range(rows):
                session.add(Item(**item_values(i)))
                await session.flush()  # one INSERT per row, like create()
    with timer.measure("bulk_insert"):
        async with Session() as session, session.begin():
            # ORM bulk INSERT with RETURNING: objects with their ids, like bulk_create()
            created = (await session.scalars(insert(BulkItem).returning(BulkItem),
                                             [item_values(i) for i in range(rows)])).all()
    assert len(created) == rows and created[-1].id is not None
    with timer.measure("select_all"):
        async with Session() as session:
            loaded = (await session.scalars(select(Item))).all()
    with timer.measure("get_by_pk"):
        async with Session() as session:
            for i in range(1, lookups + 1):
                await session.get(Item, i)
    async with Session() as session:
        loaded = (await session.scalars(select(Item))).all()
        with timer.measure("update_each"):
            for item in loaded:
                item.qty += 1
                await session.flush()  # one UPDATE per object, like save()
            await session.commit()
    async with Session() as session:
        loaded = (await session.scalars(select(Item))).all()
        with timer.measure("update_batch"):
            for item in loaded:
                item.qty += 1
            await session.commit()  # the unit of work flushes the UPDATEs together
    async with Session() as session, session.begin():
        await session.execute(insert(Author), [{"name": f"author {a}"} for a in range(authors)])
        await session.execute(insert(Post), [{"author_id": a + 1, "title": f"post {p}"}
                                             for a in range(authors) for p in range(posts)])
    with timer.measure("relations"):
        async with Session() as session:
            loaded_authors = (await session.scalars(select(Author).options(selectinload(Author.posts)))).all()
            total = sum(len(author.posts) for author in loaded_authors)
    assert total == authors * posts
    await engine.dispose()
    return timer.results


# ---------------------------------------------------------------------------
# Tortoise ORM
# ---------------------------------------------------------------------------

def tortoise_models() -> types.SimpleNamespace:
    from tortoise import fields
    from tortoise.models import Model

    class Item(Model):
        id = fields.IntField(primary_key=True)
        name = fields.CharField(max_length=255)
        qty = fields.IntField()
        price = fields.FloatField()
        active = fields.BooleanField()

        class Meta:
            table = "bench_items"

    class BulkItem(Model):
        id = fields.IntField(primary_key=True)
        name = fields.CharField(max_length=255)
        qty = fields.IntField()
        price = fields.FloatField()
        active = fields.BooleanField()

        class Meta:
            table = "bench_bulk"

    class Author(Model):
        id = fields.IntField(primary_key=True)
        name = fields.CharField(max_length=255)

        class Meta:
            table = "bench_authors"

    class Post(Model):
        id = fields.IntField(primary_key=True)
        author: Any = fields.ForeignKeyField("models.Author", related_name="posts")
        title = fields.CharField(max_length=255)

        class Meta:
            table = "bench_posts"

    # Tortoise discovers models by module name.
    module = types.ModuleType("bench_tortoise_models")
    for cls in (Item, BulkItem, Author, Post):
        cls.__module__ = module.__name__
        setattr(module, cls.__name__, cls)
    sys.modules[module.__name__] = module
    return types.SimpleNamespace(Item=Item, BulkItem=BulkItem, Author=Author, Post=Post, module=module.__name__)


async def run_tortoise(sizes: Dict[str, int], models: types.SimpleNamespace) -> Dict[str, float]:
    from tortoise import Tortoise
    from tortoise.transactions import in_transaction

    Item, BulkItem, Author, Post = models.Item, models.BulkItem, models.Author, models.Post
    timer = Timer()
    rows, lookups, authors, posts = sizes["rows"], sizes["lookups"], sizes["authors"], sizes["posts"]
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": [models.module]})
    await Tortoise.generate_schemas()

    with timer.measure("insert"):
        async with in_transaction():
            for i in range(rows):
                await Item.create(**item_values(i))
    with timer.measure("bulk_insert"):
        await BulkItem.bulk_create([BulkItem(**item_values(i)) for i in range(rows)])
    with timer.measure("select_all"):
        loaded = await Item.all()
    with timer.measure("get_by_pk"):
        for i in range(1, lookups + 1):
            await Item.get(id=i)
    with timer.measure("update_each"):
        async with in_transaction():
            for item in loaded:
                item.qty += 1
                await item.save()  # Tortoise writes every column
    loaded = await Item.all()
    with timer.measure("update_batch"):
        for item in loaded:
            item.qty += 1
        await Item.bulk_update(loaded, fields=["qty"])
    await Author.bulk_create([Author(name=f"author {a}") for a in range(authors)])
    await Post.bulk_create([Post(author_id=a + 1, title=f"post {p}") for a in range(authors) for p in range(posts)])
    with timer.measure("relations"):
        loaded_authors = await Author.all().prefetch_related("posts")
        total = sum(len(list(author.posts)) for author in loaded_authors)
    assert total == authors * posts
    await Tortoise.close_connections()
    return timer.results


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def orm_version(orm: str) -> str:
    if orm == "aiosqlite":
        import aiosqlite
        return aiosqlite.__version__
    if orm == "lunarphase":
        import lunarphase
        return lunarphase.__version__
    if orm == "sqlalchemy":
        import sqlalchemy
        return sqlalchemy.__version__
    import tortoise
    return tortoise.__version__


def worker(orm: str, sizes: Dict[str, int], repeat: int) -> Dict[str, Any]:
    """Run one ORM's workloads ``repeat`` times (in this process) and return medians."""
    try:
        version = orm_version(orm)
        models = {"aiosqlite": lambda: None, "lunarphase": lunarphase_models,
                  "sqlalchemy": sqlalchemy_models, "tortoise": tortoise_models}[orm]()
    except ImportError as exc:
        return {"orm": orm, "skipped": f"not installed ({exc.name})"}
    runner: Callable[..., Any] = {"aiosqlite": run_aiosqlite, "lunarphase": run_lunarphase,
                                  "sqlalchemy": run_sqlalchemy, "tortoise": run_tortoise}[orm]
    runs: List[Dict[str, float]] = []
    for _ in range(repeat):
        args = (sizes,) if orm == "aiosqlite" else (sizes, models)
        runs.append(asyncio.run(runner(*args)))
    medians = {name: statistics.median(run[name] for run in runs) for name in WORKLOADS}
    return {"orm": orm, "version": version, "seconds": medians}


NAMES = {"aiosqlite": "aiosqlite (no ORM)", "lunarphase": "LunarPhaseORM", "sqlalchemy": "SQLAlchemy",
         "tortoise": "Tortoise ORM"}


def markdown(report: Dict[str, Any]) -> str:
    sizes = report["sizes"]
    results = [r for r in report["results"] if "seconds" in r]
    orms = [r for r in results if r["orm"] != "aiosqlite"]
    header = ["Workload"] + [f"{NAMES[r['orm']]} {r['version']}" for r in results]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for name, label in WORKLOADS.items():
        fastest = min(r["seconds"][name] for r in orms) if orms else None
        cells = []
        for r in results:
            value = f"{r['seconds'][name] * 1000:.1f} ms"
            cells.append(f"**{value}**" if r["orm"] != "aiosqlite" and r["seconds"][name] == fastest else value)
        lines.append("| " + " | ".join([label.format(**sizes)] + cells) + " |")
    notes = [f"- {NAMES[r['orm']]}: skipped, {r['skipped']}" for r in report["results"] if "skipped" in r]
    env = report["environment"]
    lines += ["", f"Median of {report['repeat']} runs; lower is better; the fastest ORM is in bold. "
                  f"SQLite in memory, Python {env['python']}, {env['platform']}."]
    return "\n".join(lines + notes) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rows", type=int, default=1000)
    parser.add_argument("--lookups", type=int, default=500)
    parser.add_argument("--authors", type=int, default=100)
    parser.add_argument("--posts", type=int, default=10, help="posts per author")
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--orm", action="append", choices=ORMS, help="run only these (repeatable)")
    parser.add_argument("--json-out", help="also write the results to this JSON file")
    parser.add_argument("--worker", choices=ORMS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    sizes = {"rows": args.rows, "lookups": min(args.lookups, args.rows), "authors": args.authors,
             "posts": args.posts}

    if args.worker:
        print(json.dumps(worker(args.worker, sizes, args.repeat)))
        return

    results = []
    for orm in args.orm or ORMS:
        command = [sys.executable, os.path.abspath(__file__), "--worker", orm, "--repeat", str(args.repeat),
                   "--rows", str(args.rows), "--lookups", str(sizes["lookups"]),
                   "--authors", str(args.authors), "--posts", str(args.posts)]
        done = subprocess.run(command, capture_output=True, text=True, check=False)
        if done.returncode != 0:
            sys.stderr.write(done.stderr)
            raise SystemExit(f"{orm} failed")
        results.append(json.loads(done.stdout.strip().splitlines()[-1]))
    report = {
        "sizes": sizes, "repeat": args.repeat, "results": results,
        "environment": {"python": platform.python_version(), "platform": f"{platform.system()} {platform.machine()}"},
    }
    if args.json_out:
        with open(args.json_out, "w") as handle:
            json.dump(report, handle, indent=2)
    print(markdown(report), end="")


if __name__ == "__main__":
    main()
