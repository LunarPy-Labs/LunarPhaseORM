# Pindah dari SQLAlchemy

SQLAlchemy memisahkan data (mapped class) dari proses menyimpannya (`Session`). LunarPhaseORM adalah ORM **Active Record**: object menyimpan dirinya sendiri, dan Unit of Work tersedia ketika kamu ingin batching ala SQLAlchemy. Halaman ini memetakan apa yang sudah kamu kenal di SQLAlchemy 2.x (async) dan Alembic ke LunarPhaseORM, dan menyebutkan terus terang apa yang berbeda atau belum tersedia.

Untuk melihat semuanya dipraktikkan, [tutorial](../tutorial/index.md) membangun sebuah blog kecil; setiap bab diakhiri kotak *Terbiasa dengan Django atau SQLAlchemy?*.

---

## Perbedaan yang paling penting {#the-differences-that-matter-most}

1. **Tidak ada session yang perlu dioper ke mana-mana.** `create_engine()` mengatur engine default; `await post.save()` dan `await Post.where(...).all()` memakainya.
2. **Penulisan terjadi saat kamu memanggilnya.** `save()`, `create()`, dan `delete()` langsung menjalankan SQL-nya. Untuk pola "kumpulkan perubahan, flush sekali", pakai Unit of Work.
3. **Lazy loading bisa dipakai dengan `await`.** `await post.author` memuat relasinya; tidak ada error `MissingGreenlet`. Loop atas hasil sebuah query memuat setiap relasi untuk semua hasil itu dengan satu query, mirip dengan `selectinload()`.
4. **Field dideklarasikan dengan class field,** bukan anotasi `Mapped[...]`, dan bersifat nullable secara default.
5. **Migrasi sudah terpasang:** `lunarphase make:migration` adalah autogenerate, `lunarphase migrate` adalah `upgrade head`.
6. **Tiga database:** SQLite, PostgreSQL, dan MySQL, dengan hasil yang sama di ketiganya.
7. **Tidak ada Core expression language.** Query builder mencakup query pada model; untuk hal lainnya, tulis SQL dengan `engine.fetch_all()` atau `Raw()`.

---

## Engine dan session {#engine-and-session}

| SQLAlchemy | LunarPhaseORM |
|---|---|
| `create_async_engine("postgresql+asyncpg://...")` | `create_engine("postgresql://...")` (`postgresql+asyncpg://` juga bisa) |
| `pool_size`, `pool_recycle`, `echo=True` | nama yang sama di `create_engine()`; tidak ada `max_overflow`: `pool_size` adalah batas maksimumnya |
| `async_sessionmaker`, `AsyncSession` | tidak diperlukan; `UnitOfWork()` kalau kamu membutuhkannya |
| `session.add(obj)` lalu `await session.commit()` | `await obj.save()`, atau `uow.register_new(obj)` di dalam Unit of Work |
| `async with session.begin():` | `async with engine.transaction():`, atau `async with UnitOfWork().begin():` untuk melacak object yang dimuat |
| `session.begin_nested()` | `engine.transaction()` bersarang (sebuah savepoint) |
| `await session.get(Post, 1)` | `await Post.where(id=1).first()` |
| `await session.refresh(obj)` | muat ulang: `obj = await Post.where(id=obj.id).first()` |
| identity map milik session | identity map milik Unit of Work; di luar Unit of Work, setiap query mengembalikan object baru |
| `await session.delete(obj)` | `await obj.delete()` |

[Terhubung ke database](../getting-started.md) · [Transaksi dan Unit of Work](../unit-of-work.md)

## Model {#models}

| SQLAlchemy | LunarPhaseORM |
|---|---|
| `class Base(DeclarativeBase)`, `class Post(Base)` | `class Post(Model)` |
| `__tablename__ = "posts"` | opsional: default-nya adalah nama class dalam huruf kecil ditambah `s` |
| `id: Mapped[int] = mapped_column(primary_key=True)` | `id` otomatis, atau `PrimaryKeyField()` |
| `title: Mapped[str] = mapped_column(String(255))` | `title = StringField(nullable=False)` |
| `body: Mapped[Optional[str]]` | `body = StringField()` (nullable adalah default-nya) |
| `mapped_column(default=0)`, `unique=True`, `index=True` | `IntegerField(default=0)`, `unique=True`, `index=True` |
| `ForeignKey("authors.id", ondelete="CASCADE")` | `ForeignKeyField(Author, on_delete="CASCADE")` |
| `relationship(back_populates="posts")` | `author = BelongsTo(Author)`, dan `posts = HasMany(lambda: Post)` di `Author` |
| `relationship(secondary=post_tags)` | `BelongsToMany(lambda: Tag, through=lambda: PostTag)` |
| `__table_args__ = (Index(...), UniqueConstraint(...))` | `__indexes__ = [Index(...), Index(..., unique=True)]` |
| `JSON`, `Boolean`, `DateTime`, `Float` | `JSONField`, `BooleanField`, `DateTimeField`, `FloatField` |
| `Numeric`, `Uuid`, `Date`, `Text`, `Enum` | **belum tersedia** |
| `@event.listens_for(Post, "before_insert")` | method hook di model: `before_create`, `after_save`, ... |

[Model dan field](../models-and-fields.md)

## Query {#queries}

| SQLAlchemy | LunarPhaseORM |
|---|---|
| `(await session.scalars(select(Post).where(Post.views > 10))).all()` | `await Post.where(Post.views > 10).all()` |
| `(await session.scalars(stmt)).first()` | `await query.first()` |
| `or_()`, `and_()`, `not_()` | nama yang sama, dari `lunarphase` |
| `Post.id.in_([...])`, `Post.body.is_(None)` | `Post.id.in_([...])`, `Post.body.is_null()` (atau `== None`) |
| `.like()`, `.ilike()` | sama; `ilike()` mengabaikan huruf besar-kecil di semua database |
| `.order_by(Post.id.desc())` | `.order_by(Post.id, "desc")` atau `.order_by("id", "desc")` |
| `.limit()`, `.offset()` | sama |
| `select(func.count()).select_from(Post)` | `await Post.query().count()` |
| `func.sum(Post.views)` | `Sum(Post.views)`, atau `await query.sum(Post.views)` |
| `.group_by()`, `.having()` | sama, dengan `.values()` untuk baris berupa dict |
| `select(Post.title)` dan `.scalars()` | `await query.values("title")` |
| `.join(Author)` | `.join(Author, on=Post.author_id == Author.id)` (kondisinya wajib ditulis) |
| `options(selectinload(Post.tags))`, `joinedload` | `.with_relations("tags")` |
| `update(Post).where(...).values(views=Post.views + 1)` | `await Post.where(...).update(views=Post.views + 1)` |
| `delete(Post).where(...)` | `await Post.where(...).delete()` |
| `insert(Post).values([...])` | `await Post.bulk_create([...])` |
| `.cte()`, `.union()` | `.cte()`, `.union()`, `.intersect()`, `.except_()` |
| `text("...")` | `Raw("...", *params)` di dalam kondisi, atau `await engine.fetch_all(sql, params)` |
| `with_for_update()` | **belum tersedia** |
| `insert().on_conflict_do_update()` | **belum tersedia** |
| `stream()`, `yield_per()` | **belum tersedia**; lakukan loop per halaman dengan `paginate()` |

[Query](../query-builder.md)

## Alembic {#alembic}

| Alembic | LunarPhaseORM |
|---|---|
| `alembic revision --autogenerate -m "..."` | `lunarphase make:migration <name>` |
| `alembic upgrade head` | `lunarphase migrate` |
| `alembic downgrade -1` | `lunarphase rollback --step 1` |
| `alembic current`, `alembic history` | `lunarphase status` |
| `op.execute()`, `op.alter_column(new_column_name=...)` | migrasi yang [ditulis manual](../migrations-cli.md#writing-a-migration-by-hand) |
| `env.py`, `alembic.ini` | `LUNARPHASE_DATABASE_URL` dan `LUNARPHASE_MODELS` |

[Migrasi, seeder, dan CLI](../migrations-cli.md)

## Testing {#testing}

| SQLAlchemy | LunarPhaseORM |
|---|---|
| fixture session yang melakukan rollback setelah setiap test | fixture yang memanggil `MigrationRunner().fresh()` pada database test |
| `SQLAlchemyModelFactory` dari factory_boy | `class PostFactory(Factory[Post])` |

[Tutorial bab 9](../tutorial/09-testing.md)
