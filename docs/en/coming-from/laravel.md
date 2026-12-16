# Coming from Laravel (Eloquent)

LunarPhaseORM borrows Eloquent's style (`Post::create()` becomes `Post.create()`, `$post->save()` becomes `post.save()`) and Artisan's command names (`migrate`, `rollback`, `fresh`, `db:seed`). This page maps what you know from Laravel to LunarPhaseORM, and says plainly what is different or not available yet.

To see it all in action, the [tutorial](../tutorial/index.md) builds a small blog; every chapter ends with a *Coming from Laravel?* box.

---

## The differences that matter most

1. **Every database call is awaited.** Python web servers handle many requests in one process, so database calls are written with `await`: `posts = await Post.where(...).all()`. Without `await`, nothing runs.
2. **Models declare their columns,** and migrations are **generated** from the models. You never write `Schema::create()`.
3. **Fields are nullable by default,** the opposite of Laravel's schema builder. Write `nullable=False` for required columns.
4. **Table names are simpler:** the class name in lower case plus `s` (`BlogPost` → `blogposts`, `Category` → `categorys`). Set `__tablename__` to get Laravel's `blog_posts` or `categories`.
5. **No mass-assignment guard.** There is no `$fillable`: passing a name that is not a field raises `TypeError`. Validate request data with Pydantic schemas generated from the model.
6. **No N+1 surprises.** A loop over a query's results loads each relation for all of them with one query, like `Model::automaticallyEagerLoadRelationships()`, but on by default.
7. **An optional Unit of Work** tracks loaded objects and saves every change in one transaction, something Eloquent does not have. Web integrations use one per request.

---

## Configuration

| Laravel | LunarPhaseORM |
|---|---|
| `DB_CONNECTION`, `DB_HOST`, `DB_DATABASE`, ... in `.env` | one URL: `create_engine("postgresql://user:pass@host/db")`, usually from `LUNARPHASE_DATABASE_URL` |
| `config/database.php` options | `create_engine()` options: `pool_size`, `pool_recycle`, `replicas`, ... |
| read/write connections | `create_engine(url, replicas=[...])` |
| `DB::listen()`, query log | `create_engine(url, echo=True)` or the `lunarphase.sql` logger |
| `php artisan serve` | `uvicorn main:app --reload` (FastAPI) |

[Connecting to a database](../getting-started.md)

## Models

| Eloquent | LunarPhaseORM |
|---|---|
| `class Post extends Model` | `class Post(Model)` |
| `protected $table = 'blog_posts';` | `__tablename__ = "blog_posts"` |
| `$primaryKey = 'code'; $incrementing = false; $keyType = 'string';` | `code = StringField(primary_key=True)` |
| `$fillable`, `$guarded` | not needed; unknown names raise `TypeError` |
| `$casts = ['meta' => 'array', 'is_active' => 'boolean', 'seen_at' => 'datetime']` | field types: `JSONField`, `BooleanField`, `DateTimeField` |
| `$attributes = ['views' => 0]` | `views = IntegerField(default=0)` |
| `use SoftDeletes;` | `class Post(SoftDeletes)` |
| `creating`, `saved`, `deleting`, ... events and observers | hook methods on the model: `before_create`, `after_save`, `before_delete`, ... |
| accessors and mutators | a Python `@property`, or a `before_save` hook that normalises values |
| `$hidden`, `toArray()`, API Resources | `Post.to_pydantic(exclude=[...])` schemas |
| `$timestamps` (`created_at`, `updated_at`) | **not available yet**: add `DateTimeField`s and set them in `before_save` |
| local scopes (`scopePublished`) | **not available yet**: a classmethod that returns a query works the same way (below) |
| global scopes | **not available yet** |

A local scope as a classmethod:

```python
class Post(Model):
    published = BooleanField(default=False)

    @classmethod
    def published_only(cls):
        return cls.where(published=True)

posts = await Post.published_only().order_by("id", "desc").all()
```

[Models and fields](../models-and-fields.md)

## Migrations and Artisan

| Laravel | LunarPhaseORM |
|---|---|
| `php artisan make:migration` and the `Schema` builder | change the model, then `lunarphase make:migration <name>`: the SQL is generated |
| `php artisan migrate` (`--force` in production) | `lunarphase migrate` (never asks for confirmation) |
| `migrate:rollback` (`--step`, `--batch`), `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `migrate:status` | `rollback` (`--step`, `--batch`), `reset`, `refresh`, `fresh`, `status`; the `migrate:` names work as aliases |
| `$table->string('title')` | `title = StringField()` |
| `->nullable()` | the default; `nullable=False` for required columns |
| `->default(0)` | `default=0` |
| `->unique()`, `->index()`, `$table->index(['a', 'b'])` | `unique=True`, `index=True`, `__indexes__ = [Index("a", "b")]` |
| `$table->foreignId('author_id')->constrained()->cascadeOnDelete()` | `author_id = ForeignKeyField(Author, on_delete="CASCADE")` |
| `$table->renameColumn()`, data changes | a migration you [write by hand](../migrations-cli.md#writing-a-migration-by-hand) |
| `$table->text()`, `decimal()`, `uuid()`, `date()`, `enum()`, `timestamps()` | **not available yet** |
| `php artisan make:seeder`, `db:seed`, `migrate:fresh --seed` | `lunarphase make:seeder`, `db:seed`, `fresh --seed` |
| `Post::factory()->count(3)->create()` | `await PostFactory.create_many(3)` with `class PostFactory(Factory[Post])` |

[Migrations, seeders and the CLI](../migrations-cli.md)

## Queries

| Eloquent | LunarPhaseORM |
|---|---|
| `Post::all()` | `await Post.all()` |
| `Post::find(1)` | `await Post.where(id=1).first()` |
| `Post::findOrFail(1)` | in web apps: `await get_or_404(Post, 1)`; elsewhere check for `None` |
| `Post::where('views', '>', 10)->get()` | `await Post.where(Post.views > 10).all()` |
| `->where('published', true)` | `.where(published=True)` |
| `->orWhere(...)` | `.or_where(...)`, or `or_(...)` inside `where()` |
| `->whereIn('id', $ids)`, `whereNotIn` | `.where(Post.id.in_(ids))`, `.not_in(...)` |
| `->whereNull('body')`, `whereNotNull` | `.where(Post.body.is_null())`, `.is_not_null()` |
| `->whereBetween('views', [1, 10])` | `.where(Post.views.between(1, 10))` |
| `->where('title', 'like', '%a%')` | `.where(Post.title.like("%a%"))`, or `ilike()` to ignore case on every database |
| `->when($term, fn ($q) => $q->where(...))` | `if term: query = query.where(...)` (queries are immutable values) |
| `->orderBy('title')`, `->orderByDesc('id')` | `.order_by("title")`, `.order_by("id", "desc")` |
| `->take(10)->skip(20)` | `.limit(10).offset(20)` |
| `->paginate(15)` | `items, total, pages = await query.paginate(page=page, per_page=15)` |
| `->count()`, `->exists()`, `->sum('views')`, `avg`, `min`, `max` | the same names, awaited: `await query.sum(Post.views)` |
| `->select('id', 'title')` | `.select("id", "title")` |
| `->pluck('title')` | `[row["title"] for row in await query.values("title")]` |
| `->groupBy('author_id')->having(...)` | `.select(Post.author_id, Count()).group_by(Post.author_id).having(...).values()` |
| `->join('authors', ...)` | `.join(Author, on=Post.author_id == Author.id)` |
| `->increment('views')` | `await Post.where(...).update(views=Post.views + 1)` |
| `->update([...])`, `->delete()` on a query | `await query.update(...)`, `await query.delete()` |
| `Post::insert([...])` | `await Post.bulk_create([...])` |
| `DB::select()`, `DB::statement()` | `await engine.fetch_all(sql, params)`, `await engine.execute(sql, params)` |
| `firstOrCreate`, `updateOrCreate`, `upsert` | **not available yet** |
| `chunk()`, `lazy()`, `cursor()` | **not available yet**; loop over `paginate()` pages |
| `lockForUpdate()`, `sharedLock()` | **not available yet** |

[Querying](../query-builder.md)

## Saving and deleting

| Eloquent | LunarPhaseORM |
|---|---|
| `Post::create([...])` | `await Post.create(title=..., ...)` |
| `$post->save()`, `$post->delete()` | `await post.save()`, `await post.delete()` |
| `$post->isDirty()`, `getDirty()` | `post.is_dirty`, `post.get_dirty_changes()` |
| `$post->fresh()`, `refresh()` | load it again: `post = await Post.where(id=post.id).first()` |
| `$post->restore()`, `forceDelete()`, `withTrashed()`, `onlyTrashed()` | `await post.restore()`, `force_delete()`, `with_trashed()`, `only_trashed()` |

## Relations

| Eloquent | LunarPhaseORM |
|---|---|
| `belongsTo`, `hasMany`, `hasOne` methods | `BelongsTo(Author)`, `HasMany(lambda: Post)`, `HasOne(...)` attributes |
| `belongsToMany(Tag::class)` | `BelongsToMany(lambda: Tag, through=lambda: PostTag)`, with the link table as a model |
| `$post->author` | `await post.author` |
| `Post::with('author', 'tags')`, `with('posts.comments')` | `Post.with_relations("author", "tags")`, `with_relations("posts.comments")` |
| `->attach()`, `->detach()`, `->sync()` | `await post.tags.attach()`, `detach()`, `sync()` |
| `$post->author()->associate($author)` | `post.author_id = author.id` |
| `$author->posts()->create([...])` | `await Post.create(author_id=author.id, ...)` |
| `Author::has('posts')`, `whereHas`, `doesntHave` | a subquery: `Author.where(Author.id.in_(Post.query().select(Post.author_id)))`, or `not_in` |
| `withCount('posts')` | **not available yet**; group and count: `Post.query().select(Post.author_id, Count()).group_by(Post.author_id).values()` |
| `morphTo`, `morphMany`, `hasManyThrough` | **not available yet** |

[Relations](../relations-and-batching.md)

## Transactions

| Laravel | LunarPhaseORM |
|---|---|
| `DB::transaction(function () { ... })` | `async with engine.transaction(): ...` |
| nested transactions (savepoints) | the same: an inner `transaction()` is a savepoint |
| no equivalent | `async with UnitOfWork().begin():` saves every change to loaded objects at the end |

[Transactions and the Unit of Work](../unit-of-work.md)

## HTTP and testing

| Laravel | LunarPhaseORM with FastAPI |
|---|---|
| routes and controllers | `@app.get("/posts/{post_id}")` on an `async def` function |
| Form Requests | `Post.to_pydantic("create")` / `("update")` schemas |
| API Resources | `response_model=Post.to_pydantic()` |
| `RefreshDatabase` | a pytest fixture that calls `MigrationRunner().fresh()` |
| `$this->postJson('/posts', [...])` | `await client.post("/posts", json={...})` with httpx |

[Web frameworks](../web-frameworks.md) · [Tutorial chapter 8](../tutorial/08-web-api.md) · [chapter 9](../tutorial/09-testing.md)
