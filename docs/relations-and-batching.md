# Relations & Auto-Batching Tutorial

This document covers relationship descriptors (`HasMany`, `BelongsTo`, `HasOne`), eager loading, and the `DeferredAutoBatcher` micro-task scheduling engine.

---

## 1. Declaring Relationships

Declare model relationships using relationship descriptors:

```python
from lunarphase import Model, PrimaryKeyField, StringField, IntegerField, HasMany, BelongsTo, HasOne

class Author(Model):
    __tablename__ = "authors"

    id = PrimaryKeyField()
    name = StringField()

    # One-to-Many: Author has many Posts
    posts = HasMany(lambda: Post, foreign_key="author_id")

    # One-to-One: Author has one Profile
    profile = HasOne(lambda: Profile, foreign_key="author_id")

class Post(Model):
    __tablename__ = "posts"

    id = PrimaryKeyField()
    author_id = IntegerField()
    title = StringField()

    # Many-to-One: Post belongs to Author
    author = BelongsTo(Author, foreign_key="author_id")

class Profile(Model):
    __tablename__ = "profiles"

    id = PrimaryKeyField()
    author_id = IntegerField()
    bio = StringField()
```

With `ForeignKeyField` columns, the database also enforces the reference and `foreign_key=` can be left out:

```python
class Post(Model):
    author_id = ForeignKeyField(Author, on_delete="CASCADE", nullable=False)
    author = BelongsTo(Author)        # finds author_id

class Author(Model):
    posts = HasMany(lambda: Post)     # finds Post.author_id
```

Deleting an author then deletes their posts in the database (`ON DELETE CASCADE`). See [Foreign Keys](models-and-fields.md#foreign-keys-foreignkeyfield).

---

## 2. Relationship Access Syntax

### 2.1 Lazy Relationship Loading

Accessing a relationship attribute asynchronously loads the related model(s):

```python
# Accessing HasMany
author = await Author.where(id=1).first()
posts = await author.posts  # Returns List[Post]

# Accessing BelongsTo
post = await Post.where(id=10).first()
author = await post.author  # Returns Optional[Author]

# Accessing HasOne
author = await Author.where(id=1).first()
profile = await author.profile  # Returns Optional[Profile]
```

---

## 3. The N+1 Problem & Auto-Batching Engine

In traditional ORMs, accessing relationships inside a loop causes $N+1$ queries:

```python
# Traditional ORM: Executes 1 SELECT for authors, then N SELECT queries inside loop!
authors = await Author.all()
for author in authors:
    posts = await author.posts  # N+1 bottleneck!
```

### Sibling Loading: Loops Without N+1

Instances returned by the same query are *siblings*. The first time a relation is accessed on one of them, LunarPhaseORM loads that relation for **all** siblings with a single `IN (...)` query and caches the result on each one. The loop above therefore runs two queries, however many authors there are:

```python
authors = await Author.all()                  # SELECT * FROM authors
for author in authors:
    posts = await author.posts                # 1st iteration: SELECT * FROM posts WHERE author_id IN (...)
    print(author.name, len(posts))            # later iterations: served from memory
```

This works for `HasMany`, `HasOne` and `BelongsTo`, and nests. The posts loaded above are siblings too, so `for post in await author.posts: await post.comments` adds a single query for all comments.

- **Caching.** Relations loaded this way stay cached on the instances. Call `instance.clear_relation_cache("posts")` (or with no arguments for all relations), or query again, to see rows written later. A changed foreign key is detected and reloaded automatically.
- **Single instances.** An instance that is not part of a multi-row result, e.g. from `first()` or `create()`, has no siblings. Each access queries again and nothing is cached.
- **Memory.** Siblings are tracked with weak references. Keeping one instance does not keep the whole result set in memory, and only the instances still alive are loaded.
- **Opting out.** For large result sets where you only touch a few relations, use `Author.query().sibling_loading(False).all()`.

### How `DeferredAutoBatcher` Coalesces Concurrent Access

For instances that are not siblings, LunarPhaseORM uses **Event Loop Micro-Task Deferred Batching**. Every relation access that is *pending at the same time* registers its key with the `DeferredAutoBatcher`, which flushes them via `asyncio.get_running_loop().call_soon()` into a single query:

```python
import asyncio

async def auto_batching_tutorial():
    authors = await Author.all()

    # All accesses start concurrently, so they are flushed into ONE query:
    # SELECT * FROM posts WHERE posts.author_id IN (?, ?, ?, ...);
    all_posts = await asyncio.gather(*(author.posts for author in authors))
    for author, posts in zip(authors, all_posts):
        print(f"Author {author.name} has {len(posts)} posts.")
```

Results coalesced this way are not cached: accessing the relation again runs a new query.

---

## 4. Eager Loading Syntax (`with_relations`)

If you prefer to pre-fetch relationships upfront, use `.with_relations()`:

```python
async def eager_loading_tutorial():
    # Eagerly loads all related posts in 1 query before entering the loop
    authors = await Author.with_relations("posts").all()

    for author in authors:
        # Still awaited, but served from memory: no query is executed.
        for post in await author.posts:
            print(f"- {author.name}: {post.title}")
```

`with_relations()` works for `HasMany`, `HasOne` and `BelongsTo`, and accepts several names at once (`with_relations("posts", "profile")`). Unknown relation names raise `ValueError`.
