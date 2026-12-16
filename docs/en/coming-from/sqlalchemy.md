# Coming from SQLAlchemy

SQLAlchemy separates the data (mapped classes) from saving it (the `Session`). LunarPhaseORM is an **Active Record** ORM: objects save themselves, and a Unit of Work is there when you want SQLAlchemy-style batching. This page maps what you know from SQLAlchemy 2.x (async) and Alembic to LunarPhaseORM, and says plainly what is different or not available yet.

To see it all in action, the [tutorial](../tutorial/index.md) builds a small blog; every chapter ends with a *Coming from Django or SQLAlchemy?* box.

---

## The differences that matter most

1. **No session to pass around.** `create_engine()` sets the default engine; `await post.save()` and `await Post.where(...).all()` use it.
2. **Writes happen when you call them.** `save()`, `create()` and `delete()` run their SQL immediately. For "collect changes, flush once", use the Unit of Work.
3. **Lazy loading works with `await`.** `await post.author` loads the relation; there is no `MissingGreenlet` error. A loop over a query's results loads each relation for all of them with one query, much like `selectinload()`.
4. **Fields are declared with field classes,** not `Mapped[...]` annotations, and are nullable by default.
5. **Migrations are built in:** `lunarphase make:migration` is autogenerate, `lunarphase migrate` is `upgrade head`.
6. **Three databases:** SQLite, PostgreSQL and MySQL, with the same results on all three.
7. **No Core expression language.** The query builder covers queries on models; for anything else, write SQL with `engine.fetch_all()` or `Raw()`.

---

## Engine and session

| SQLAlchemy | LunarPhaseORM |
|---|---|
| `create_async_engine("postgresql+asyncpg://...")` | `create_engine("postgresql://...")` (`postgresql+asyncpg://` works too) |
| `pool_size`, `pool_recycle`, `echo=True` | the same names in `create_engine()`; there is no `max_overflow`: `pool_size` is the maximum |
| `async_sessionmaker`, `AsyncSession` | not needed; `UnitOfWork()` when you want one |
| `session.add(obj)` then `await session.commit()` | `await obj.save()`, or `uow.register_new(obj)` inside a Unit of Work |
| `async with session.begin():` | `async with engine.transaction():`, or `async with UnitOfWork().begin():` to track loaded objects |
| `session.begin_nested()` | a nested `engine.transaction()` (a savepoint) |
| `await session.get(Post, 1)` | `await Post.where(id=1).first()` |
| `await session.refresh(obj)` | load it again: `obj = await Post.where(id=obj.id).first()` |
| the session's identity map | the Unit of Work's identity map; outside one, every query returns new objects |
| `await session.delete(obj)` | `await obj.delete()` |

[Connecting to a database](../getting-started.md) · [Transactions and the Unit of Work](../unit-of-work.md)

## Models

| SQLAlchemy | LunarPhaseORM |
|---|---|
| `class Base(DeclarativeBase)`, `class Post(Base)` | `class Post(Model)` |
| `__tablename__ = "posts"` | optional: the default is the class name in lower case plus `s` |
| `id: Mapped[int] = mapped_column(primary_key=True)` | automatic `id`, or `PrimaryKeyField()` |
| `title: Mapped[str] = mapped_column(String(255))` | `title = StringField(nullable=False)` |
| `body: Mapped[Optional[str]]` | `body = StringField()` (nullable is the default) |
| `mapped_column(default=0)`, `unique=True`, `index=True` | `IntegerField(default=0)`, `unique=True`, `index=True` |
| `ForeignKey("authors.id", ondelete="CASCADE")` | `ForeignKeyField(Author, on_delete="CASCADE")` |
| `relationship(back_populates="posts")` | `author = BelongsTo(Author)`, and `posts = HasMany(lambda: Post)` on `Author` |
| `relationship(secondary=post_tags)` | `BelongsToMany(lambda: Tag, through=lambda: PostTag)` |
| `__table_args__ = (Index(...), UniqueConstraint(...))` | `__indexes__ = [Index(...), Index(..., unique=True)]` |
| `JSON`, `Boolean`, `DateTime`, `Float` | `JSONField`, `BooleanField`, `DateTimeField`, `FloatField` |
| `Numeric`, `Uuid`, `Date`, `Text`, `Enum` | **not available yet** |
| `@event.listens_for(Post, "before_insert")` | hook methods on the model: `before_create`, `after_save`, ... |

[Models and fields](../models-and-fields.md)

## Queries

| SQLAlchemy | LunarPhaseORM |
|---|---|
| `(await session.scalars(select(Post).where(Post.views > 10))).all()` | `await Post.where(Post.views > 10).all()` |
| `(await session.scalars(stmt)).first()` | `await query.first()` |
| `or_()`, `and_()`, `not_()` | the same names, from `lunarphase` |
| `Post.id.in_([...])`, `Post.body.is_(None)` | `Post.id.in_([...])`, `Post.body.is_null()` (or `== None`) |
| `.like()`, `.ilike()` | the same; `ilike()` ignores case on every database |
| `.order_by(Post.id.desc())` | `.order_by(Post.id, "desc")` or `.order_by("id", "desc")` |
| `.limit()`, `.offset()` | the same |
| `select(func.count()).select_from(Post)` | `await Post.query().count()` |
| `func.sum(Post.views)` | `Sum(Post.views)`, or `await query.sum(Post.views)` |
| `.group_by()`, `.having()` | the same, with `.values()` for dict rows |
| `select(Post.title)` and `.scalars()` | `await query.values("title")` |
| `.join(Author)` | `.join(Author, on=Post.author_id == Author.id)` (the condition is required) |
| `options(selectinload(Post.tags))`, `joinedload` | `.with_relations("tags")` |
| `update(Post).where(...).values(views=Post.views + 1)` | `await Post.where(...).update(views=Post.views + 1)` |
| `delete(Post).where(...)` | `await Post.where(...).delete()` |
| `insert(Post).values([...])` | `await Post.bulk_create([...])` |
| `.cte()`, `.union()` | `.cte()`, `.union()`, `.intersect()`, `.except_()` |
| `text("...")` | `Raw("...", *params)` in conditions, or `await engine.fetch_all(sql, params)` |
| `with_for_update()` | **not available yet** |
| `insert().on_conflict_do_update()` | **not available yet** |
| `stream()`, `yield_per()` | **not available yet**; loop over `paginate()` pages |

[Querying](../query-builder.md)

## Alembic

| Alembic | LunarPhaseORM |
|---|---|
| `alembic revision --autogenerate -m "..."` | `lunarphase make:migration <name>` |
| `alembic upgrade head` | `lunarphase migrate` |
| `alembic downgrade -1` | `lunarphase rollback --step 1` |
| `alembic current`, `alembic history` | `lunarphase status` |
| `op.execute()`, `op.alter_column(new_column_name=...)` | a migration [written by hand](../migrations-cli.md#writing-a-migration-by-hand) |
| `env.py`, `alembic.ini` | `LUNARPHASE_DATABASE_URL` and `LUNARPHASE_MODELS` |

[Migrations, seeders and the CLI](../migrations-cli.md)

## Testing

| SQLAlchemy | LunarPhaseORM |
|---|---|
| a session fixture that rolls back after each test | a fixture that calls `MigrationRunner().fresh()` on a test database |
| factory_boy's `SQLAlchemyModelFactory` | `class PostFactory(Factory[Post])` |

[Tutorial chapter 9](../tutorial/09-testing.md)
