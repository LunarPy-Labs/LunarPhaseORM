# 5. Relations between tables

!!! abstract "In this chapter"

    - Go from a post to its author, and from an author to their posts
    - Understand the "N+1 queries" problem, and why LunarPhaseORM avoids it
    - Load related rows in advance with `with_relations()`
    - Know when a loaded relation is reused, and how to refresh it

---

## Declare the relations

So far a post knows its author only as a number, `author_id`. **Relations** let you go from one object to another: from a post to its `Author` object, from an author to a list of `Post` objects.

Add the highlighted lines to `models.py`:

```python title="models.py" hl_lines="1 7 15"
--8<-- "docs_src/tutorial/models/05.py"
```

`author = BelongsTo(Author)`
:   "Each post **belongs to** one author." It uses the post's `author_id` column, which LunarPhaseORM finds by itself because it is a `ForeignKeyField` pointing at `Author`.

`posts = HasMany(lambda: Post)`
:   "An author **has many** posts." It finds the `author_id` column on `Post` the same way.

    Why `lambda: Post`? `Author` is defined before `Post`, so when Python reads the `Author` class, the name `Post` does not exist yet. `lambda: Post` is a tiny function that looks the name up later, when the relation is first used.

The relation types:

| Relation | Meaning | Example | Gives you |
|---|---|---|---|
| `BelongsTo` | this row points to one row of another table | a post's author | one object, or `None` |
| `HasMany` | many rows of another table point to this row | an author's posts | a list |
| `HasOne` | one row of another table points to this row | an author's profile | one object, or `None` |
| `BelongsToMany` | many-to-many, through a link table | posts and tags | a list (next chapter) |

## No migration this time

Relations are not columns: they only use `author_id`, which already exists. Ask for a migration anyway:

```bash
lunarphase make:migration add_relations
```

```text title="Output"
--8<-- "docs_src/tutorial/output/make-migration-relations.txt"
```

No file is created; the tables stay as they are.

The program of this chapter is `relations.py`. Like `finding_data.py`, it adds the sample data first, so start from an empty database with `lunarphase fresh --force`. The whole file is at the [end of this chapter](#the-whole-program).

## From a post to its author

```python
--8<-- "docs_src/tutorial/blog/relations.py:belongs_to"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt:1:2"
```

- `post.author_id` is just the number stored in the row.
- `await post.author` gives you the `Author` object it points to. It needs `await` because it may have to ask the database.

## From an author to their posts

```python
--8<-- "docs_src/tutorial/blog/relations.py:has_many"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt:3:3"
```

`await ada.posts` returns a list of `Post` objects, the posts whose `author_id` is Ada's `id`.

## The N+1 problem, and why you don't have it

A very common task: list every author with their posts.

```python
--8<-- "docs_src/tutorial/blog/relations.py:loop"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt:4:8"
```

`engine.echo` shows that the loop sent **two** queries in total.

Many ORMs would send one query for the authors, then **one more query per author** inside the loop: 1 + N queries, the famous **"N+1 problem"**. With 3 authors that is 4 queries; with 100 authors, 101. Each query is a round trip to the database, so a page that lists 100 authors on a database 1 ms away waits at least a tenth of a second for nothing. The usual cure is to remember to load the relation in advance, and the usual bug is forgetting to.

LunarPhaseORM avoids it by itself. The three authors came from one query, so they are **siblings**. The first time the loop reads `author.posts`, LunarPhaseORM loads the posts of **all** the siblings at once (`WHERE posts.author_id IN (1, 2, 3)`) and gives each author their share. The other iterations read from memory. This is called **sibling loading**, and it is on by default.

## Loading in advance: `with_relations()`

You can also ask for a relation up front:

```python
--8<-- "docs_src/tutorial/blog/relations.py:eager"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt:9:14"
```

`with_relations("author")` loads each post's author right after the posts, in one extra query, before your loop starts. Afterwards, `await post.author` never queries the database.

Both ways send the same two queries here. `with_relations()` is useful when:

- you pass the objects on, for example to a web response, and want everything loaded before;
- you need relations of relations: `Author.with_relations("posts.tags")` loads the posts, then their tags.

## Loaded relations are remembered

```python
--8<-- "docs_src/tutorial/blog/relations.py:cache"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt:15:17"
```

Once loaded, `grace.posts` is kept on the object, so reading it again costs nothing. The flip side: a post created later is not in that list.

- `grace.clear_relation_cache("posts")` forgets the loaded list, so the next `await grace.posts` asks the database again. Without an argument, it forgets every relation of the object.
- Loading Grace again with a new query also gives you fresh relations.
- An object that came alone, from `first()` or `create()`, has no siblings. Its relations are loaded on each access and not kept.

## The whole program

??? example "relations.py"

    ```python title="relations.py"
    --8<-- "docs_src/tutorial/blog/relations.py"
    ```

```bash
lunarphase fresh --force
python relations.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/relations.txt"
```

## Common mistakes

??? failure "`<coroutine object DeferredAutoBatcher.load at 0x...>` or `AttributeError: 'coroutine' object has no attribute 'name'`"

    A relation was used without `await`: `post.author.name`. Write `(await post.author).name`, or first `author = await post.author`.

??? failure "`NameError: name 'Post' is not defined`"

    A relation names a class that is defined further down the file: `HasMany(Post)` inside `Author`. Write `HasMany(lambda: Post)`.

??? failure "A new row does not appear in a relation"

    The relation was loaded before the row was added, and the loaded list is reused. Call `obj.clear_relation_cache("posts")` or load the object again.

## Coming from another framework?

??? tip "Coming from Laravel?"

    | Eloquent | LunarPhaseORM |
    |---|---|
    | `public function author() { return $this->belongsTo(Author::class); }` | `author = BelongsTo(Author)` |
    | `public function posts() { return $this->hasMany(Post::class); }` | `posts = HasMany(lambda: Post)` |
    | `$post->author` | `await post.author` |
    | `$author->posts` | `await author.posts` |
    | `Post::with('author')->get()` | `await Post.with_relations("author").all()` |
    | `Author::with('posts.tags')` | `Author.with_relations("posts.tags")` |

    Laravel 12.8 added `automaticallyEagerLoadRelationships()`, which works like sibling loading. In LunarPhaseORM it is on by default.

??? tip "Coming from Django or SQLAlchemy?"

    - **Django:** a `ForeignKey` gives you both directions (`post.author`, `author.post_set`). Here you declare each direction you want. `select_related()` and `prefetch_related()` are both `with_relations()`. Django runs one query per object in a loop unless you prefetch; sibling loading makes the loop cheap without it.
    - **SQLAlchemy:** `relationship()` is `BelongsTo` / `HasMany`. In async SQLAlchemy, reading an unloaded relation raises `MissingGreenlet` unless you use `selectinload()` or `awaitable_attrs`. Here `await post.author` always works, and siblings are loaded together much like `selectinload()` does.

---

**Summary:** you declared `BelongsTo` and `HasMany` relations (no migration needed), followed them with `await`, saw sibling loading turn N+1 queries into two, preloaded relations with `with_relations()`, and refreshed a loaded relation with `clear_relation_cache()`.

**Next:** [6. Changing your models](06-changing-models.md), where the blog gets tags and view counts.
