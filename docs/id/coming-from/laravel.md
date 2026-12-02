# Pindah dari Laravel (Eloquent)

LunarPhaseORM meminjam gaya Eloquent (`Post::create()` menjadi `Post.create()`, `$post->save()` menjadi `post.save()`) dan nama-nama perintah Artisan (`migrate`, `rollback`, `fresh`, `db:seed`). Halaman ini memetakan apa yang sudah kamu kenal di Laravel ke LunarPhaseORM, dan menyebutkan terus terang apa yang berbeda atau belum tersedia.

Untuk melihat semuanya dipraktikkan, [tutorial](../tutorial/index.md) membangun sebuah blog kecil; setiap bab diakhiri kotak *Terbiasa dengan Laravel?*.

---

## Perbedaan yang paling penting {#the-differences-that-matter-most}

1. **Setiap pemanggilan database di-`await`.** Web server Python menangani banyak request dalam satu proses, jadi pemanggilan database ditulis dengan `await`: `posts = await Post.where(...).all()`. Tanpa `await`, tidak ada yang dijalankan.
2. **Model mendeklarasikan kolom-kolomnya,** dan migrasi **dibuat otomatis** dari model. Kamu tidak pernah menulis `Schema::create()`.
3. **Field bersifat nullable secara default,** kebalikan dari schema builder Laravel. Tulis `nullable=False` untuk kolom yang wajib diisi.
4. **Nama tabel lebih sederhana:** nama class dalam huruf kecil ditambah `s` (`BlogPost` → `blogposts`, `Category` → `categorys`). Isi `__tablename__` untuk mendapat `blog_posts` atau `categories` seperti di Laravel.
5. **Tidak ada perlindungan mass assignment.** Tidak ada `$fillable`: mengoper nama yang bukan field akan memunculkan `TypeError`. Validasi data request dengan schema Pydantic yang dibuat dari model.
6. **Tidak ada kejutan N+1.** Loop atas hasil sebuah query memuat setiap relasi untuk semua hasil itu dengan satu query, seperti `Model::automaticallyEagerLoadRelationships()`, tapi aktif secara default.
7. **Unit of Work opsional** melacak object yang dimuat dan menyimpan setiap perubahan dalam satu transaksi, sesuatu yang tidak dimiliki Eloquent. Integrasi web memakai satu Unit of Work per request.

---

## Konfigurasi {#configuration}

| Laravel | LunarPhaseORM |
|---|---|
| `DB_CONNECTION`, `DB_HOST`, `DB_DATABASE`, ... di `.env` | satu URL: `create_engine("postgresql://user:pass@host/db")`, biasanya dari `LUNARPHASE_DATABASE_URL` |
| opsi di `config/database.php` | opsi `create_engine()`: `pool_size`, `pool_recycle`, `replicas`, ... |
| koneksi read/write | `create_engine(url, replicas=[...])` |
| `DB::listen()`, query log | `create_engine(url, echo=True)` atau logger `lunarphase.sql` |
| `php artisan serve` | `uvicorn main:app --reload` (FastAPI) |

[Terhubung ke database](../getting-started.md)

## Model {#models}

| Eloquent | LunarPhaseORM |
|---|---|
| `class Post extends Model` | `class Post(Model)` |
| `protected $table = 'blog_posts';` | `__tablename__ = "blog_posts"` |
| `$primaryKey = 'code'; $incrementing = false; $keyType = 'string';` | `code = StringField(primary_key=True)` |
| `$fillable`, `$guarded` | tidak diperlukan; nama yang tidak dikenal memunculkan `TypeError` |
| `$casts = ['meta' => 'array', 'is_active' => 'boolean', 'seen_at' => 'datetime']` | tipe field: `JSONField`, `BooleanField`, `DateTimeField` |
| `$attributes = ['views' => 0]` | `views = IntegerField(default=0)` |
| `use SoftDeletes;` | `class Post(SoftDeletes)` |
| event `creating`, `saved`, `deleting`, ... dan observer | method hook di model: `before_create`, `after_save`, `before_delete`, ... |
| accessor dan mutator | `@property` Python, atau hook `before_save` yang menormalkan nilai |
| `$hidden`, `toArray()`, API Resources | schema `Post.to_pydantic(exclude=[...])` |
| `$timestamps` (`created_at`, `updated_at`) | **belum tersedia**: tambahkan field `DateTimeField` dan isi nilainya di `before_save` |
| local scope (`scopePublished`) | **belum tersedia**: classmethod yang mengembalikan query bekerja dengan cara yang sama (lihat di bawah) |
| global scope | **belum tersedia** |

Local scope sebagai classmethod:

```python
class Post(Model):
    published = BooleanField(default=False)

    @classmethod
    def published_only(cls):
        return cls.where(published=True)

posts = await Post.published_only().order_by("id", "desc").all()
```

[Model dan field](../models-and-fields.md)

## Migrasi dan Artisan {#migrations-and-artisan}

| Laravel | LunarPhaseORM |
|---|---|
| `php artisan make:migration` dan `Schema` builder | ubah model, lalu `lunarphase make:migration <name>`: SQL-nya dibuat otomatis |
| `php artisan migrate` (`--force` di production) | `lunarphase migrate` (tidak pernah meminta konfirmasi) |
| `migrate:rollback` (`--step`, `--batch`), `migrate:reset`, `migrate:refresh`, `migrate:fresh`, `migrate:status` | `rollback` (`--step`, `--batch`), `reset`, `refresh`, `fresh`, `status`; nama-nama `migrate:` bisa dipakai sebagai alias |
| `$table->string('title')` | `title = StringField()` |
| `->nullable()` | sudah menjadi default; `nullable=False` untuk kolom yang wajib diisi |
| `->default(0)` | `default=0` |
| `->unique()`, `->index()`, `$table->index(['a', 'b'])` | `unique=True`, `index=True`, `__indexes__ = [Index("a", "b")]` |
| `$table->foreignId('author_id')->constrained()->cascadeOnDelete()` | `author_id = ForeignKeyField(Author, on_delete="CASCADE")` |
| `$table->renameColumn()`, perubahan data | migrasi yang kamu [tulis manual](../migrations-cli.md#writing-a-migration-by-hand) |
| `$table->text()`, `decimal()`, `uuid()`, `date()`, `enum()`, `timestamps()` | **belum tersedia** |
| `php artisan make:seeder`, `db:seed`, `migrate:fresh --seed` | `lunarphase make:seeder`, `db:seed`, `fresh --seed` |
| `Post::factory()->count(3)->create()` | `await PostFactory.create_many(3)` dengan `class PostFactory(Factory[Post])` |

[Migrasi, seeder, dan CLI](../migrations-cli.md)

## Query {#queries}

| Eloquent | LunarPhaseORM |
|---|---|
| `Post::all()` | `await Post.all()` |
| `Post::find(1)` | `await Post.where(id=1).first()` |
| `Post::findOrFail(1)` | di aplikasi web: `await get_or_404(Post, 1)`; di tempat lain, periksa apakah hasilnya `None` |
| `Post::where('views', '>', 10)->get()` | `await Post.where(Post.views > 10).all()` |
| `->where('published', true)` | `.where(published=True)` |
| `->orWhere(...)` | `.or_where(...)`, atau `or_(...)` di dalam `where()` |
| `->whereIn('id', $ids)`, `whereNotIn` | `.where(Post.id.in_(ids))`, `.not_in(...)` |
| `->whereNull('body')`, `whereNotNull` | `.where(Post.body.is_null())`, `.is_not_null()` |
| `->whereBetween('views', [1, 10])` | `.where(Post.views.between(1, 10))` |
| `->where('title', 'like', '%a%')` | `.where(Post.title.like("%a%"))`, atau `ilike()` untuk mengabaikan huruf besar-kecil di semua database |
| `->when($term, fn ($q) => $q->where(...))` | `if term: query = query.where(...)` (query adalah nilai yang immutable) |
| `->orderBy('title')`, `->orderByDesc('id')` | `.order_by("title")`, `.order_by("id", "desc")` |
| `->take(10)->skip(20)` | `.limit(10).offset(20)` |
| `->paginate(15)` | `items, total, pages = await query.paginate(page=page, per_page=15)` |
| `->count()`, `->exists()`, `->sum('views')`, `avg`, `min`, `max` | nama yang sama, di-`await`: `await query.sum(Post.views)` |
| `->select('id', 'title')` | `.select("id", "title")` |
| `->pluck('title')` | `[row["title"] for row in await query.values("title")]` |
| `->groupBy('author_id')->having(...)` | `.select(Post.author_id, Count()).group_by(Post.author_id).having(...).values()` |
| `->join('authors', ...)` | `.join(Author, on=Post.author_id == Author.id)` |
| `->increment('views')` | `await Post.where(...).update(views=Post.views + 1)` |
| `->update([...])`, `->delete()` pada query | `await query.update(...)`, `await query.delete()` |
| `Post::insert([...])` | `await Post.bulk_create([...])` |
| `DB::select()`, `DB::statement()` | `await engine.fetch_all(sql, params)`, `await engine.execute(sql, params)` |
| `firstOrCreate`, `updateOrCreate`, `upsert` | **belum tersedia** |
| `chunk()`, `lazy()`, `cursor()` | **belum tersedia**; lakukan loop per halaman dengan `paginate()` |
| `lockForUpdate()`, `sharedLock()` | **belum tersedia** |

[Query](../query-builder.md)

## Menyimpan dan menghapus {#saving-and-deleting}

| Eloquent | LunarPhaseORM |
|---|---|
| `Post::create([...])` | `await Post.create(title=..., ...)` |
| `$post->save()`, `$post->delete()` | `await post.save()`, `await post.delete()` |
| `$post->isDirty()`, `getDirty()` | `post.is_dirty`, `post.get_dirty_changes()` |
| `$post->fresh()`, `refresh()` | muat ulang: `post = await Post.where(id=post.id).first()` |
| `$post->restore()`, `forceDelete()`, `withTrashed()`, `onlyTrashed()` | `await post.restore()`, `force_delete()`, `with_trashed()`, `only_trashed()` |

## Relasi {#relations}

| Eloquent | LunarPhaseORM |
|---|---|
| method `belongsTo`, `hasMany`, `hasOne` | atribut `BelongsTo(Author)`, `HasMany(lambda: Post)`, `HasOne(...)` |
| `belongsToMany(Tag::class)` | `BelongsToMany(lambda: Tag, through=lambda: PostTag)`, dengan tabel penghubung sebagai model |
| `$post->author` | `await post.author` |
| `Post::with('author', 'tags')`, `with('posts.comments')` | `Post.with_relations("author", "tags")`, `with_relations("posts.comments")` |
| `->attach()`, `->detach()`, `->sync()` | `await post.tags.attach()`, `detach()`, `sync()` |
| `$post->author()->associate($author)` | `post.author_id = author.id` |
| `$author->posts()->create([...])` | `await Post.create(author_id=author.id, ...)` |
| `Author::has('posts')`, `whereHas`, `doesntHave` | subquery: `Author.where(Author.id.in_(Post.query().select(Post.author_id)))`, atau `not_in` |
| `withCount('posts')` | **belum tersedia**; kelompokkan lalu hitung: `Post.query().select(Post.author_id, Count()).group_by(Post.author_id).values()` |
| `morphTo`, `morphMany`, `hasManyThrough` | **belum tersedia** |

[Relasi](../relations-and-batching.md)

## Transaksi {#transactions}

| Laravel | LunarPhaseORM |
|---|---|
| `DB::transaction(function () { ... })` | `async with engine.transaction(): ...` |
| transaksi bersarang (savepoint) | sama: `transaction()` yang di dalam menjadi savepoint |
| tidak ada padanannya | `async with UnitOfWork().begin():` menyimpan setiap perubahan pada object yang dimuat di akhir |

[Transaksi dan Unit of Work](../unit-of-work.md)

## HTTP dan testing {#http-and-testing}

| Laravel | LunarPhaseORM dengan FastAPI |
|---|---|
| route dan controller | `@app.get("/posts/{post_id}")` pada function `async def` |
| Form Requests | schema `Post.to_pydantic("create")` / `("update")` |
| API Resources | `response_model=Post.to_pydantic()` |
| `RefreshDatabase` | fixture pytest yang memanggil `MigrationRunner().fresh()` |
| `$this->postJson('/posts', [...])` | `await client.post("/posts", json={...})` dengan httpx |

[Framework web](../web-frameworks.md) · [Tutorial bab 8](../tutorial/08-web-api.md) · [bab 9](../tutorial/09-testing.md)
