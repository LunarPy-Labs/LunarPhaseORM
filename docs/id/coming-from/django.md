# Pindah dari Django

LunarPhaseORM akan terasa akrab kalau kamu mengenal ORM Django: model dengan field, migrasi yang dibuat otomatis, filter dengan keyword, `bulk_create()`. Halaman ini memetakan apa yang sudah kamu kenal di Django ke LunarPhaseORM, dan menyebutkan terus terang apa yang berbeda atau belum tersedia.

Untuk melihat semuanya dipraktikkan, [tutorial](../tutorial/index.md) membangun sebuah blog kecil; setiap bab diakhiri kotak *Terbiasa dengan Django atau SQLAlchemy?*.

---

## Perbedaan yang paling penting {#the-differences-that-matter-most}

1. **Async sejak dari dasarnya.** Setiap pemanggilan database di-`await` (`await Post.where(...).all()`); tidak ada API sinkron dan tidak ada method kembaran berawalan `a`.
2. **Tidak ada manager.** Method ada langsung di model: `Post.objects.filter(...)` menjadi `Post.where(...)`, `Post.objects.create(...)` menjadi `Post.create(...)`.
3. **Field bersifat nullable secara default,** kebalikan dari `null=False` di Django. Tulis `nullable=False` untuk kolom yang wajib diisi.
4. **Relasi dideklarasikan di setiap sisi yang kamu pakai.** `ForeignKeyField` adalah kolomnya; `BelongsTo` dan `HasMany` adalah relasinya, dan tidak ada `post_set` otomatis.
5. **Nama tabel** adalah nama class dalam huruf kecil ditambah `s` (`posts`), tanpa awalan nama app. Isi `__tablename__` untuk memilih nama sendiri.
6. **Migrasi berisi SQL** untuk database tempat migrasi itu dibuat, bukan operations.
7. **Tidak ada N+1 di dalam loop:** loop atas hasil sebuah query memuat setiap relasi untuk semua hasil itu dengan satu query, tanpa `prefetch_related()`.
8. **Bukan web framework:** tidak ada admin, form, atau URL routing. Pakai bersama FastAPI, Litestar, Sanic, atau Starlette.

---

## Pengaturan {#settings}

| Django | LunarPhaseORM |
|---|---|
| `DATABASES = {...}` di settings | `create_engine("postgresql://user:pass@host/db")`, biasanya dari `LUNARPHASE_DATABASE_URL` |
| `CONN_MAX_AGE`, opsi koneksi | opsi `create_engine()`: `pool_size`, `pool_recycle`, `connect_args` |
| database router untuk replica | `create_engine(url, replicas=[...])` |
| logging `django.db.backends` | `create_engine(url, echo=True)` atau logger `lunarphase.sql` |

[Terhubung ke database](../getting-started.md)

## Model dan field {#models-and-fields}

| Django | LunarPhaseORM |
|---|---|
| `class Post(models.Model)` | `class Post(Model)` |
| `models.CharField(max_length=200)` | `StringField()` (selalu sampai 255 karakter) |
| `IntegerField`, `FloatField`, `BooleanField`, `DateTimeField`, `JSONField` | nama yang sama |
| `null=False` (default Django) | `nullable=False` (default LunarPhaseORM adalah `True`) |
| `default=...`, `unique=True`, `db_index=True`, `primary_key=True` | `default=...`, `unique=True`, `index=True`, `primary_key=True` |
| `ForeignKey(Author, on_delete=models.CASCADE, related_name="posts")` | `author_id = ForeignKeyField(Author, on_delete="CASCADE")`, ditambah `author = BelongsTo(Author)` dan, di `Author`, `posts = HasMany(lambda: Post)` |
| `OneToOneField` | `ForeignKeyField(..., unique=True)` dengan `HasOne` di sisi lainnya |
| `ManyToManyField(Tag)` | `BelongsToMany(lambda: Tag, through=lambda: PostTag)` dengan tabel penghubung yang dideklarasikan sebagai model, seperti `through=` |
| `class Meta: db_table`, `indexes`, `abstract = True` | `__tablename__`, `__indexes__ = [Index(...)]`, `__abstract__ = True` |
| `auto_now_add`, `auto_now` | **belum tersedia**: isi nilainya di hook `before_save` |
| signal `pre_save`, `post_save`, `pre_delete` | method hook di model: `before_save`, `after_save`, `before_delete`, ... |
| `TextField`, `DecimalField`, `UUIDField`, `DateField`, `choices=` | **belum tersedia** |
| `blank=`, `validators=`, `full_clean()` | validasi input dengan schema `Post.to_pydantic("create")` |

[Model dan field](../models-and-fields.md)

## Migrasi {#migrations}

| Django | LunarPhaseORM |
|---|---|
| `manage.py makemigrations` | `lunarphase make:migration <name>` |
| `manage.py migrate` | `lunarphase migrate` |
| `manage.py migrate app 0003` (kembali ke sebuah versi) | `lunarphase rollback --step N` atau `--batch N` |
| `manage.py showmigrations` | `lunarphase status` |
| `manage.py sqlmigrate` | buka file migrasinya: isinya SQL |
| `RunPython`, `RunSQL` | migrasi yang [ditulis manual](../migrations-cli.md#writing-a-migration-by-hand) |
| fixture dan `loaddata` | seeder: `lunarphase make:seeder`, `lunarphase db:seed` |

[Migrasi, seeder, dan CLI](../migrations-cli.md)

## Query {#queries}

| Django | LunarPhaseORM |
|---|---|
| `Post.objects.all()` | `await Post.all()` |
| `Post.objects.get(pk=1)` | `await Post.where(id=1).first()`, yang mengembalikan `None`, bukan memunculkan exception |
| `filter(published=True)` | `where(published=True)` |
| `exclude(published=True)` | `where(~(Post.published == True))` |
| `filter(views__gt=10)`, `__gte`, `__lt`, `__lte` | `where(Post.views > 10)`, `>=`, `<`, `<=` |
| `filter(id__in=[1, 2])` | `where(id__in=[1, 2])` atau `where(Post.id.in_([1, 2]))` |
| `filter(body__isnull=True)` | `where(Post.body.is_null())` |
| `filter(title__icontains="orm")` | `where(Post.title.ilike("%orm%"))` |
| `filter(views__range=(1, 10))` | `where(Post.views.between(1, 10))` |
| `Q(a) \| Q(b)`, `Q(a) & Q(b)`, `~Q(a)` | `or_(a, b)` atau `a \| b`, `a & b`, `~a`, dengan kondisi yang ditulis lewat model |
| `F("views") + 1` | `Post.views + 1` |
| `order_by("-created_at", "title")` | `order_by("created_at", "desc").order_by("title")` |
| `[:10]`, `[20:30]` | `.limit(10)`, `.offset(20).limit(10)` |
| `count()`, `exists()` | `await query.count()`, `await query.exists()` |
| `aggregate(Sum("views"))` | `await query.sum(Post.views)` (juga `avg`, `min`, `max`) |
| `values("author_id").annotate(n=Count("id"))` | `.select(Post.author_id, Count().as_("n")).group_by(Post.author_id).values()` |
| `values_list("title", flat=True)` | `[row["title"] for row in await query.values("title")]` |
| `only("id", "title")` | `.select("id", "title")` |
| `select_related("author")`, `prefetch_related("tags")` | `.with_relations("author")`, `.with_relations("tags")` |
| `bulk_create([...])`, `bulk_update(objs, fields)` | `await Post.bulk_create([...])`, `await Post.bulk_update(objs)` (field yang berubah dicarikan untukmu) |
| `filter(...).update(...)`, `.delete()` | `await Post.where(...).update(...)`, `.delete()` |
| `Post.objects.raw("SELECT ...")` | `await Post.raw("SELECT ...", params)` |
| `connection.cursor()` | `await engine.fetch_all(sql, params)`, `await engine.execute(sql, params)` |
| `get_or_create()`, `update_or_create()` | **belum tersedia** |
| `select_for_update()` | **belum tersedia** |
| `iterator()` | **belum tersedia**; lakukan loop per halaman dengan `paginate()` |

[Query](../query-builder.md)

## Object {#objects}

| Django | LunarPhaseORM |
|---|---|
| `Post.objects.create(...)` | `await Post.create(...)` |
| `post.save()`, `save(update_fields=[...])` | `await post.save()`, yang selalu hanya mengirim field yang berubah |
| `post.delete()` | `await post.delete()` |
| `post.refresh_from_db()` | muat ulang: `post = await Post.where(id=post.id).first()` |
| `post.author` (query lazy) | `await post.author` |
| `author.post_set.all()` | `await author.posts`, dengan `posts = HasMany(lambda: Post)` yang sudah dideklarasikan |
| `post.tags.add()`, `remove()`, `set()`, `clear()` | `await post.tags.attach()`, `detach()`, `sync()`, `detach()` tanpa argumen |

[Relasi](../relations-and-batching.md)

## Transaksi {#transactions}

| Django | LunarPhaseORM |
|---|---|
| `with transaction.atomic():` | `async with engine.transaction():` |
| `atomic()` bersarang (savepoint) | sama: `transaction()` yang di dalam menjadi savepoint |
| `ATOMIC_REQUESTS = True` | integrasi web memberi setiap request satu Unit of Work, yang juga menyimpan object yang berubah untukmu |
| `transaction.on_commit()` | **belum tersedia** |

[Transaksi dan Unit of Work](../unit-of-work.md)

## Testing {#testing}

| Django | LunarPhaseORM |
|---|---|
| `TestCase` dengan database test | fixture pytest yang mengarahkan aplikasi ke database test dan memanggil `MigrationRunner().fresh()` |
| factory_boy | `class PostFactory(Factory[Post])` |
| test `Client` / `APIClient` dari DRF | `httpx.AsyncClient` dengan `httpx.ASGITransport(app=app)` |

[Tutorial bab 9](../tutorial/09-testing.md)
