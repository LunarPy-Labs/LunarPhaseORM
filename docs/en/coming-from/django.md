# Coming from Django

LunarPhaseORM will feel familiar if you know Django's ORM: models with fields, generated migrations, keyword filters, `bulk_create()`. This page maps what you know from Django to LunarPhaseORM, and says plainly what is different or not available yet.

To see it all in action, the [tutorial](../tutorial/index.md) builds a small blog; every chapter ends with a *Coming from Django or SQLAlchemy?* box.

---

## The differences that matter most

1. **Async from the ground up.** Every database call is awaited (`await Post.where(...).all()`); there is no synchronous API and no `a`-prefixed twin methods.
2. **No manager.** Methods live on the model: `Post.objects.filter(...)` becomes `Post.where(...)`, `Post.objects.create(...)` becomes `Post.create(...)`.
3. **Fields are nullable by default,** the opposite of Django's `null=False`. Write `nullable=False` for required columns.
4. **Relations are declared on both sides you use.** A `ForeignKeyField` is the column; `BelongsTo` and `HasMany` are the relations, and there is no automatic `post_set`.
5. **Table names** are the class name in lower case plus `s` (`posts`), without the app prefix. Set `__tablename__` to choose.
6. **Migrations contain SQL** for the database they were generated against, instead of operations.
7. **No N+1 in loops:** a loop over a query's results loads each relation for all of them with one query, without `prefetch_related()`.
8. **Not a web framework:** no admin, forms or URL routing. Use it with FastAPI, Litestar, Sanic or Starlette.

---

## Settings

| Django | LunarPhaseORM |
|---|---|
| `DATABASES = {...}` in settings | `create_engine("postgresql://user:pass@host/db")`, usually from `LUNARPHASE_DATABASE_URL` |
| `CONN_MAX_AGE`, connection options | `create_engine()` options: `pool_size`, `pool_recycle`, `connect_args` |
| database routers for replicas | `create_engine(url, replicas=[...])` |
| `django.db.backends` logging | `create_engine(url, echo=True)` or the `lunarphase.sql` logger |

[Connecting to a database](../getting-started.md)

## Models and fields

| Django | LunarPhaseORM |
|---|---|
| `class Post(models.Model)` | `class Post(Model)` |
| `models.CharField(max_length=200)` | `StringField()` (always up to 255 characters) |
| `IntegerField`, `FloatField`, `BooleanField`, `DateTimeField`, `JSONField` | the same names |
| `null=False` (Django's default) | `nullable=False` (LunarPhaseORM's default is `True`) |
| `default=...`, `unique=True`, `db_index=True`, `primary_key=True` | `default=...`, `unique=True`, `index=True`, `primary_key=True` |
| `ForeignKey(Author, on_delete=models.CASCADE, related_name="posts")` | `author_id = ForeignKeyField(Author, on_delete="CASCADE")`, plus `author = BelongsTo(Author)` and, on `Author`, `posts = HasMany(lambda: Post)` |
| `OneToOneField` | `ForeignKeyField(..., unique=True)` with `HasOne` on the other side |
| `ManyToManyField(Tag)` | `BelongsToMany(lambda: Tag, through=lambda: PostTag)` with the link table declared as a model, like `through=` |
| `class Meta: db_table`, `indexes`, `abstract = True` | `__tablename__`, `__indexes__ = [Index(...)]`, `__abstract__ = True` |
| `auto_now_add`, `auto_now` | **not available yet**: set the value in a `before_save` hook |
| `pre_save`, `post_save`, `pre_delete` signals | hook methods on the model: `before_save`, `after_save`, `before_delete`, ... |
| `TextField`, `DecimalField`, `UUIDField`, `DateField`, `choices=` | **not available yet** |
| `blank=`, `validators=`, `full_clean()` | validate input with `Post.to_pydantic("create")` schemas |

[Models and fields](../models-and-fields.md)

## Migrations

| Django | LunarPhaseORM |
|---|---|
| `manage.py makemigrations` | `lunarphase make:migration <name>` |
| `manage.py migrate` | `lunarphase migrate` |
| `manage.py migrate app 0003` (back to a version) | `lunarphase rollback --step N` or `--batch N` |
| `manage.py showmigrations` | `lunarphase status` |
| `manage.py sqlmigrate` | open the migration file: it is SQL |
| `RunPython`, `RunSQL` | a migration [written by hand](../migrations-cli.md#writing-a-migration-by-hand) |
| fixtures and `loaddata` | seeders: `lunarphase make:seeder`, `lunarphase db:seed` |

[Migrations, seeders and the CLI](../migrations-cli.md)

## Queries

| Django | LunarPhaseORM |
|---|---|
| `Post.objects.all()` | `await Post.all()` |
| `Post.objects.get(pk=1)` | `await Post.where(id=1).first()`, which returns `None` instead of raising |
| `filter(published=True)` | `where(published=True)` |
| `exclude(published=True)` | `where(~(Post.published == True))` |
| `filter(views__gt=10)`, `__gte`, `__lt`, `__lte` | `where(Post.views > 10)`, `>=`, `<`, `<=` |
| `filter(id__in=[1, 2])` | `where(id__in=[1, 2])` or `where(Post.id.in_([1, 2]))` |
| `filter(body__isnull=True)` | `where(Post.body.is_null())` |
| `filter(title__icontains="orm")` | `where(Post.title.ilike("%orm%"))` |
| `filter(views__range=(1, 10))` | `where(Post.views.between(1, 10))` |
| `Q(a) \| Q(b)`, `Q(a) & Q(b)`, `~Q(a)` | `or_(a, b)` or `a \| b`, `a & b`, `~a`, with conditions written on the model |
| `F("views") + 1` | `Post.views + 1` |
| `order_by("-created_at", "title")` | `order_by("created_at", "desc").order_by("title")` |
| `[:10]`, `[20:30]` | `.limit(10)`, `.offset(20).limit(10)` |
| `count()`, `exists()` | `await query.count()`, `await query.exists()` |
| `aggregate(Sum("views"))` | `await query.sum(Post.views)` (also `avg`, `min`, `max`) |
| `values("author_id").annotate(n=Count("id"))` | `.select(Post.author_id, Count().as_("n")).group_by(Post.author_id).values()` |
| `values_list("title", flat=True)` | `[row["title"] for row in await query.values("title")]` |
| `only("id", "title")` | `.select("id", "title")` |
| `select_related("author")`, `prefetch_related("tags")` | `.with_relations("author")`, `.with_relations("tags")` |
| `bulk_create([...])`, `bulk_update(objs, fields)` | `await Post.bulk_create([...])`, `await Post.bulk_update(objs)` (changed fields are found for you) |
| `filter(...).update(...)`, `.delete()` | `await Post.where(...).update(...)`, `.delete()` |
| `Post.objects.raw("SELECT ...")` | `await Post.raw("SELECT ...", params)` |
| `connection.cursor()` | `await engine.fetch_all(sql, params)`, `await engine.execute(sql, params)` |
| `get_or_create()`, `update_or_create()` | **not available yet** |
| `select_for_update()` | **not available yet** |
| `iterator()` | **not available yet**; loop over `paginate()` pages |

[Querying](../query-builder.md)

## Objects

| Django | LunarPhaseORM |
|---|---|
| `Post.objects.create(...)` | `await Post.create(...)` |
| `post.save()`, `save(update_fields=[...])` | `await post.save()`, which always sends only the changed fields |
| `post.delete()` | `await post.delete()` |
| `post.refresh_from_db()` | load it again: `post = await Post.where(id=post.id).first()` |
| `post.author` (lazy query) | `await post.author` |
| `author.post_set.all()` | `await author.posts`, with `posts = HasMany(lambda: Post)` declared |
| `post.tags.add()`, `remove()`, `set()`, `clear()` | `await post.tags.attach()`, `detach()`, `sync()`, `detach()` with no argument |

[Relations](../relations-and-batching.md)

## Transactions

| Django | LunarPhaseORM |
|---|---|
| `with transaction.atomic():` | `async with engine.transaction():` |
| nested `atomic()` (savepoints) | the same: an inner `transaction()` is a savepoint |
| `ATOMIC_REQUESTS = True` | web integrations give each request a Unit of Work, which also saves changed objects for you |
| `transaction.on_commit()` | **not available yet** |

[Transactions and the Unit of Work](../unit-of-work.md)

## Testing

| Django | LunarPhaseORM |
|---|---|
| `TestCase` with a test database | a pytest fixture that points the app at a test database and calls `MigrationRunner().fresh()` |
| factory_boy | `class PostFactory(Factory[Post])` |
| the test `Client` / DRF `APIClient` | `httpx.AsyncClient` with `httpx.ASGITransport(app=app)` |

[Tutorial chapter 9](../tutorial/09-testing.md)
