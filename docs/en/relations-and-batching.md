# Relations & Auto-Batching Tutorial

This document covers relationship descriptors (`HasMany`, `BelongsTo`, `HasOne`, `BelongsToMany`), eager loading, and the `DeferredAutoBatcher` micro-task scheduling engine.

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

### Many-to-Many (`BelongsToMany`)

A many-to-many relation goes through a **pivot table** with one row per link. Declare the pivot as a model, so migrations create it with its foreign keys and a unique index:

```python
from lunarphase import BelongsToMany, ForeignKeyField, Index

class Post(Model):
    title = StringField()
    tags = BelongsToMany(lambda: Tag, through=lambda: PostTag)

class Tag(Model):
    name = StringField()
    posts = BelongsToMany(Post, through=lambda: PostTag)

class PostTag(Model):
    __tablename__ = "post_tags"
    post_id = ForeignKeyField(Post, on_delete="CASCADE", nullable=False)
    tag_id = ForeignKeyField(Tag, on_delete="CASCADE", nullable=False)
    __indexes__ = [Index("post_id", "tag_id", unique=True)]
```

The pivot columns are found from the pivot's `ForeignKeyField`s (else `post_id` / `tag_id` from the class names). Name them with `foreign_key=` (the owner's side) and `related_key=` (the other side), which a model related to itself needs. `through=` also takes a table name when the pivot has no model:

```python
class User(Model):
    name = StringField()
    following = BelongsToMany(lambda: User, through="follows", foreign_key="follower_id", related_key="followed_id")
```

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

# Accessing BelongsToMany
tags = await post.tags  # Returns List[Tag]
```

### 2.2 Linking Many-to-Many Rows

`post.tags` is awaitable and also changes the pivot rows. Pass instances or primary keys:

```python
await post.tags.attach(python, sql)          # adds links; already linked tags are skipped
await post.tags.attach(rust.id, added_by=7)  # keyword arguments fill extra pivot columns
await post.tags.detach(sql)                  # removes that link
await post.tags.detach()                     # removes every link of this post
result = await post.tags.sync([python, rust])
# {"attached": [rust.id], "detached": [...]}: exactly these tags are linked afterwards
```

- `attach()` and `detach()` return how many links they added or removed. `attach()` and `sync()` run in one transaction.
- With a pivot model, new links get its field defaults (`bulk_create()`), but its hooks do not run. Links are removed with `DELETE`.
- They clear the cached `tags` of `post`. Other instances that loaded the relation (for example `tag.posts`) keep their cached lists until reloaded or `clear_relation_cache()`.
- Related rows of a `SoftDeletes` model that are deleted are left out of `await post.tags`.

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

This works for `HasMany`, `HasOne`, `BelongsTo` and `BelongsToMany`, and nests. The posts loaded above are siblings too, so `for post in await author.posts: await post.comments` adds a single query for all comments.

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

`with_relations()` works for every relation type and accepts several names at once (`with_relations("posts", "profile")`). Unknown relation names raise `ValueError`.

### Nested Relations

Join relation names with dots to load relations of the related rows, one query per relation at every level:

```python
authors = await Author.with_relations("posts.comments.author", "posts.tags").all()
# 5 queries: authors, posts, comments, the comments' authors, tags

for author in authors:
    for post in await author.posts:            # from memory
        for comment in await post.comments:    # from memory
            print((await comment.author).name)  # from memory
```

`"posts.comments"` loads `posts` too. A row whose relation is empty (or a `NULL` foreign key) simply has nothing loaded below it. Rows that several parents share (the same tag on two posts) are loaded once.
