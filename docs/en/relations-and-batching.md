# Relations

Relations let you go from one object to related ones: from a post to its author, from an author to their posts, from a post to its tags. This guide covers declaring every relation type, reading and linking related rows, and how LunarPhaseORM loads them without "N+1" queries.

!!! tip "New to LunarPhaseORM?"

    [Chapter 5](tutorial/05-relations.md) of the tutorial introduces relations and sibling loading; [chapter 6](tutorial/06-changing-models.md) adds a many-to-many relation.

---

## Declaring relations

| Relation | Meaning | `await obj.relation` gives |
|---|---|---|
| `BelongsTo(Target, foreign_key=None)` | this row holds the key of one `Target` row | a `Target` or `None` |
| `HasMany(Target, foreign_key=None)` | many `Target` rows hold this row's key | a list of `Target` |
| `HasOne(Target, foreign_key=None)` | one `Target` row holds this row's key | a `Target` or `None` |
| `BelongsToMany(Target, through=..., foreign_key=None, related_key=None)` | rows are linked through a link table | a list of `Target` |

```python
from lunarphase import BelongsTo, ForeignKeyField, HasMany, HasOne, Model, StringField

class Author(Model):
    name = StringField()
    posts = HasMany(lambda: Post)          # Post.author_id points here
    profile = HasOne(lambda: Profile)      # Profile.author_id points here

class Post(Model):
    title = StringField()
    author_id = ForeignKeyField(Author, on_delete="CASCADE", nullable=False)
    author = BelongsTo(Author)             # uses author_id

class Profile(Model):
    author_id = ForeignKeyField(Author, unique=True)
    bio = StringField()
```

- **The target** is a class, or a `lambda` returning it when the class is defined further down the file (`lambda: Post`).
- **The foreign key** is found from the `ForeignKeyField` that points at the related model. Pass `foreign_key="..."` when there is none (a plain `IntegerField`) or more than one (`sender_id` and `recipient_id`).
- **Relations are not columns.** Adding or changing one needs no migration; only the `ForeignKeyField` columns do.
- With `ForeignKeyField`, the database also enforces the reference and its `on_delete` rule. See [Foreign keys](models-and-fields.md#foreign-keys-foreignkeyfield).

### Many-to-many (`BelongsToMany`)

A many-to-many relation goes through a **link table** (pivot table) with one row per link. Declare it as a model, so migrations create it with its foreign keys and a unique index:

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

The link table's columns are found from its `ForeignKeyField`s (else `post_id` / `tag_id` from the class names). Name them with `foreign_key=` (the owner's side) and `related_key=` (the other side), which a model related to itself needs. `through=` also takes a table name when the link table has no model:

```python
class User(Model):
    name = StringField()
    following = BelongsToMany(lambda: User, through="follows", foreign_key="follower_id", related_key="followed_id")
```

---

## Reading related rows

```python
author = await Author.where(id=1).first()
posts = await author.posts        # List[Post]
profile = await author.profile    # Optional[Profile]

post = await Post.where(id=10).first()
author = await post.author        # Optional[Author]
tags = await post.tags            # List[Tag]
```

A relation is read with `await`, because it may have to query the database. Without `await`, you get a coroutine instead of the rows.

## Linking many-to-many rows

`post.tags` is awaitable, and its methods change the link table. Pass objects or primary keys:

```python
await post.tags.attach(python, sql)          # adds links; already linked tags are skipped
await post.tags.attach(rust.id, added_by=7)  # keyword arguments fill extra columns of the link table
await post.tags.detach(sql)                  # removes that link
await post.tags.detach()                     # removes every link of this post
result = await post.tags.sync([python, rust])
# {"attached": [rust.id], "detached": [...]}: exactly these tags are linked afterwards
```

- `attach()` and `detach()` return how many links they added or removed. `attach()` and `sync()` run in one transaction.
- With a link model, new links get its field defaults (`bulk_create()`), but its hooks do not run. Links are removed with `DELETE`.
- They clear the cached `tags` of `post`. Other objects that loaded the relation (for example `tag.posts`) keep their cached lists until reloaded or `clear_relation_cache()`.
- Related rows of a `SoftDeletes` model that are deleted are left out of `await post.tags`.

---

## How related rows are loaded

### The N+1 problem

A loop that reads a relation of every row is the classic performance trap: one query for the list, then one more per row.

```python
authors = await Author.all()
for author in authors:
    posts = await author.posts   # many ORMs: one query per author
```

With 100 authors, that would be 101 queries. LunarPhaseORM runs **two**, however many authors there are, thanks to sibling loading.

### Sibling loading

Objects returned by the same query are *siblings*. The first time a relation is read on one of them, LunarPhaseORM loads that relation for **all** siblings with a single `IN (...)` query and caches the result on each one:

```python
authors = await Author.all()                  # SELECT * FROM authors
for author in authors:
    posts = await author.posts                # 1st iteration: SELECT * FROM posts WHERE author_id IN (...)
    print(author.name, len(posts))            # later iterations: served from memory
```

- It works for `HasMany`, `HasOne`, `BelongsTo` and `BelongsToMany`, and nests. The posts loaded above are siblings too, so `for post in await author.posts: await post.comments` adds a single query for all comments.
- **Single objects.** An object that is not part of a multi-row result, e.g. from `first()` or `create()`, has no siblings. Each access queries again, and nothing is cached.
- **Memory.** Siblings are tracked with weak references. Keeping one object does not keep the whole result in memory, and only the objects still alive are loaded.
- **Opting out.** For large results where you only touch a few relations, use `Author.query().sibling_loading(False).all()`.

### Loading in advance: `with_relations()`

Load relations together with the rows, before your code reads them:

```python
authors = await Author.with_relations("posts").all()   # 2 queries: authors, then their posts

for author in authors:
    for post in await author.posts:                     # still awaited, but served from memory
        print(f"- {author.name}: {post.title}")
```

`with_relations()` works for every relation type and accepts several names at once (`with_relations("posts", "profile")`). Unknown relation names raise `ValueError`.

Join names with dots to load relations of related rows, one query per relation at every level:

```python
authors = await Author.with_relations("posts.comments.author", "posts.tags").all()
# 5 queries: authors, posts, comments, the comments' authors, tags

for author in authors:
    for post in await author.posts:            # from memory
        for comment in await post.comments:    # from memory
            print((await comment.author).name)  # from memory
```

`"posts.comments"` loads `posts` too. A row whose relation is empty (or a `NULL` foreign key) simply has nothing loaded below it. Rows that several parents share (the same tag on two posts) are loaded once.

**When to prefer it over sibling loading:** when you hand the objects to code that reads relations later (a template, a serializer), and to say explicitly what a page needs.

### Concurrent access

For objects that are not siblings, relation reads that are waiting at the same moment are combined into one query:

```python
authors = [await Author.where(id=i).first() for i in (1, 2, 3)]   # three single objects

# All accesses start concurrently, so they are combined into ONE query:
# SELECT * FROM posts WHERE posts.author_id IN (?, ?, ?)
all_posts = await asyncio.gather(*(author.posts for author in authors))
```

Results combined this way are not cached: reading the relation again runs a new query.

### Caching and refreshing

- Relations loaded by sibling loading or `with_relations()` stay cached on the objects. A row added later does not appear in them.
- `obj.clear_relation_cache("posts")` forgets one relation, `obj.clear_relation_cache()` all of them; the next read queries again. Loading the object again gives fresh relations too.
- A changed foreign key is noticed: after `post.author_id = 2`, `await post.author` loads the new author.
- `ON DELETE CASCADE` and `SET NULL` run in the database and do not update objects or caches in memory.
