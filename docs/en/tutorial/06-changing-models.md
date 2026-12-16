# 6. Changing your models

!!! abstract "In this chapter"

    - Add a column to a table that already has rows
    - Add new tables, including a link table for a many-to-many relation
    - Generate, check, run and undo a migration
    - Link posts and tags, and update a counter safely

---

## What we are adding

The blog gets two new features:

- **A view counter.** Each post gets a new column, `views`.
- **Tags.** A post can have several tags, and a tag can be on several posts. This is a **many-to-many** relation.

A many-to-many relation needs a third table, a **link table** (also called a *pivot table*). Each of its rows links one post to one tag:

```text
posts                          post_tags             tags
id  title                      post_id  tag_id       id  name
3   The First Computer Bug     3        1            1   history
4   Why COBOL Reads Like ...   3        2            2   hardware
                               4        1            3   languages
                               4        3
```

Post 3 has the tags 1 and 2; post 4 has the tags 1 and 3; tag 1 is on both posts.

## Update the models

Change `models.py` to this; the highlighted lines are new:

```python title="models.py" hl_lines="3 7 8 24 27 30-39"
--8<-- "docs_src/tutorial/models/06.py"
```

`views = IntegerField(nullable=False, default=0)`
:   A required whole number. The posts that already exist have no value for it yet; `default=0` gives them `0`.

`class Tag(Model)`
:   A new table, `tags`, with a unique name.

`class PostTag(Model)`
:   The link table. Without `__tablename__` it would be called `posttags`; `post_tags` is easier to read.

    - Two foreign keys point at a post and a tag. `on_delete="CASCADE"` removes the links of a deleted post or tag (the tags themselves stay).
    - `Index("post_id", "tag_id", unique=True)` makes each post-and-tag pair unique, so a post cannot get the same tag twice.

`tags = BelongsToMany(lambda: Tag, through=lambda: PostTag)`
:   "A post **belongs to many** tags, through `PostTag`." The `Tag` class has the opposite relation, `posts`.

## Generate the migration

```bash
lunarphase make:migration add_tags_and_views
```

```text title="Output"
--8<-- "docs_src/tutorial/output/make-migration-tags.txt"
```

LunarPhaseORM compared the models with the database and found three changes. Read the file before running it:

```python title="migrations/1796200670_add_tags_and_views.py"
--8<-- "docs_src/tutorial/output/migration-tags-file.py.txt"
```

- `ALTER TABLE posts ADD COLUMN views ... DEFAULT 0` adds the column; every existing post gets `0`.
- Two `CREATE TABLE` statements and two unique indexes create `tags` and `post_tags`.
- `downgrade()` does the opposite, in reverse order: drop `post_tags`, drop `tags`, drop the `views` column.

!!! note "A required column without a default"

    Had you written `IntegerField(nullable=False)` without `default=`, the existing posts would have no value to put in it. LunarPhaseORM then adds the column as nullable first; you fill in the values, and the next migration makes it required. Giving a `default=` avoids that extra step. See [Changed Columns](../migrations-cli.md#adding-a-not-null-column-to-a-table-with-rows).

## Run it

```bash
lunarphase migrate
```

```text title="Output"
--8<-- "docs_src/tutorial/output/migrate-tags.txt"
```

```bash
lunarphase status
```

```text title="Output"
--8<-- "docs_src/tutorial/output/status-tags.txt"
```

The new migration ran in **batch 2**: this `migrate` was the second one.

## Undo it with `rollback`

Suppose you notice a mistake right after migrating. `rollback` runs `downgrade()` for every migration of the last batch:

```bash
lunarphase rollback
```

```text title="Output"
--8<-- "docs_src/tutorial/output/rollback.txt"
```

```bash
lunarphase status
```

```text title="Output"
--8<-- "docs_src/tutorial/output/status-rolled-back.txt"
```

The migration is pending again: the `views` column and the two tables are gone. To fix a mistake you would now change the model, delete the migration file, and generate a new one. Here nothing is wrong, so apply it again:

```bash
lunarphase migrate
```

!!! warning "Rolling back deletes data"

    `downgrade()` drops tables and columns together with their data. On a real application's database, prefer a new migration that fixes the problem going forward.

## Tags in action

The program of this chapter is `tags.py`. Start from an empty database:

```bash
lunarphase fresh --force
```

```text title="Output"
--8<-- "docs_src/tutorial/output/fresh-tags.txt"
```

`fresh` drops every table and runs **all** migrations again, so both of them run, as one batch.

### The new column

```python
--8<-- "docs_src/tutorial/blog/tags.py:views"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt:1:1"
```

The sample data does not mention `views`, so every post got the default, `0`.

### Link tags to posts

```python
--8<-- "docs_src/tutorial/blog/tags.py:attach"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt:2:2"
```

- `await post.tags.attach(tag, ...)` adds rows to `post_tags`, one per tag.
- `await post.tags` (without a method) reads the tags, like any other relation.

### The other direction

```python
--8<-- "docs_src/tutorial/blog/tags.py:other_side"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt:3:3"
```

`Tag.posts` reads the same link table from the tag's side.

### Change the links

```python
--8<-- "docs_src/tutorial/blog/tags.py:sync"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt:4:7"
```

| Method | What it does | Returns |
|---|---|---|
| `attach(a, b, ...)` | adds links; tags already linked are skipped | how many links were added |
| `detach(a, ...)` | removes those links; `detach()` with nothing removes all | how many links were removed |
| `sync([a, b])` | makes the post have **exactly** these tags | the ids it attached and detached |

The `sync()` result uses the tags' ids: `history` is 1, `hardware` 2, `languages` 3. Tags and posts themselves are never deleted by these methods; only the links are.

### Add 1 to a counter

```python
--8<-- "docs_src/tutorial/blog/tags.py:update"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt:8:9"
```

`Post.where(...).update(views=Post.views + 1)` sends one statement, `UPDATE posts SET views = views + 1 WHERE ...`. The database does the addition itself.

Why not `bug.views += 1` and `await bug.save()`? If two visitors open the post at the same moment, both programs read `5`, both write `6`, and one view is lost. With `Post.views + 1`, the database adds 1 twice: `7`.

`update()` changes the database, not the objects already in your program: `bug` still says `0` until you load it again.

## The whole program

??? example "tags.py"

    ```python title="tags.py"
    --8<-- "docs_src/tutorial/blog/tags.py"
    ```

```bash
lunarphase fresh --force
python tags.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/tags.txt"
```

## Common mistakes

??? failure "I edited a migration that had already run, and nothing happened"

    `migrate` only runs files it has not recorded yet. Either roll back first (`lunarphase rollback`), edit, and migrate again, or, better, generate a new migration for the change.

??? failure "`OperationalError: near "DROP": syntax error` during `lunarphase rollback`"

    Undoing this migration removes the `views` column, and SQLite can only remove columns from version 3.35 (2021) on. Your Python comes with an older SQLite; check with:

    ```bash
    python -c "import sqlite3; print(sqlite3.sqlite_version)"
    ```

    The failed rollback changed nothing. Install a newer Python, or skip the rollback step: the rest of the tutorial does not need it.

??? failure "`sqlite3.IntegrityError: UNIQUE constraint failed: tags.name`"

    A tag with that name already exists. Load it with `await Tag.where(name="history").first()` instead of creating it again.

??? failure "`attach()` did nothing, and a `RuntimeWarning` mentions `never awaited`"

    `post.tags.attach(tag)` needs `await`, like every database call.

??? failure "`sqlite3.OperationalError: table posts has no column named views`"

    The model has the new field, but the database does not have the column yet: the migration was not generated or not run. Run `lunarphase make:migration ...` and `lunarphase migrate`. (Reading or sorting by the column gives a similar `no such column` error.)

## Coming from another framework?

??? tip "Coming from Laravel?"

    - You never write `$table->integer('views')->default(0)`: you add the field to the model, and `make:migration` writes the `ALTER TABLE`.
    - `belongsToMany(Tag::class)` is `BelongsToMany(lambda: Tag, through=lambda: PostTag)`. You name the link table yourself instead of relying on the `post_tag` convention.
    - `attach()`, `detach()` and `sync()` have the same names: `$post->tags()->attach($id)` becomes `await post.tags.attach(tag)`.
    - `Post::where(...)->increment('views')` becomes `await Post.where(...).update(views=Post.views + 1)`.

??? tip "Coming from Django or SQLAlchemy?"

    - **Django:** `ManyToManyField` creates the link table for you; here you declare it, like Django's `through=`. `post.tags.add()`, `remove()` and `set()` are `attach()`, `detach()` and `sync()`. `F("views") + 1` is `Post.views + 1`.
    - **SQLAlchemy:** the link table is the `secondary=` of a `relationship()`. Instead of `post.tags.append(tag)` and a commit, call `await post.tags.attach(tag)`, which writes immediately. Migrations are like Alembic's autogenerate, including the `downgrade()`.

---

**Summary:** you added a column and two tables by changing the models, read and ran the generated migration, undid it with `rollback` and applied it again, linked posts and tags with `attach()`, `detach()` and `sync()`, and increased a counter safely inside the database.

**Next:** [7. Transactions](07-transactions.md), where several changes succeed or fail together.
