# Cheat sheet

The most used code on one page, for looking things up quickly. Every Python snippet here comes from one script that the test suite runs, so it works as shown. Each section links to the guide with the details.

---

## Install and connect

```bash
pip install lunarphase-orm                 # SQLite included
pip install "lunarphase-orm[postgres]"     # PostgreSQL
pip install "lunarphase-orm[mysql]"        # MySQL
pip install "lunarphase-orm[fastapi]"      # FastAPI integration and Pydantic schemas
```

```python
--8<-- "docs_src/reference/cheatsheet.py:connect"
```

[Connecting to a database](getting-started.md)

## Models

```python
--8<-- "docs_src/reference/cheatsheet.py:models"
```

Field types: `StringField`, `IntegerField`, `FloatField`, `BooleanField`, `DateTimeField`, `JSONField`, `ForeignKeyField`, `PrimaryKeyField`. Options: `nullable`, `default`, `unique`, `index`, `primary_key`. Relations: `BelongsTo`, `HasMany`, `HasOne`, `BelongsToMany`. Hooks: `before_` / `after_` + `save`, `create`, `update`, `delete`, `restore`.

[Models and fields](models-and-fields.md) · [Relations](relations-and-batching.md)

## Migrations and the CLI

```bash
export LUNARPHASE_DATABASE_URL=sqlite:///app.db   # or --database-url on each command
export LUNARPHASE_MODELS=myapp.models             # or --models

lunarphase make:migration add_comments    # compare models with the database, write a file
lunarphase migrate                        # apply pending migrations (one batch)
lunarphase status                         # applied and pending migrations
lunarphase rollback                       # undo the last batch (--step N, --batch N)
lunarphase fresh --force --seed           # development only: drop every table, migrate, seed
lunarphase make:seeder DatabaseSeeder     # seeders/database_seeder.py
lunarphase db:seed                        # run DatabaseSeeder (--class Name)
```

[Migrations, seeders and the CLI](migrations-cli.md)

## Create

```python
--8<-- "docs_src/reference/cheatsheet.py:create"
```

## Read

```python
--8<-- "docs_src/reference/cheatsheet.py:read"
```

## Filter

```python
--8<-- "docs_src/reference/cheatsheet.py:filter"
```

[Querying: filtering](query-builder.md#filtering)

## Sort, limit, select

```python
--8<-- "docs_src/reference/cheatsheet.py:sort"
```

## Aggregates and grouping

```python
--8<-- "docs_src/reference/cheatsheet.py:aggregate"
```

[Querying: aggregates](query-builder.md#aggregates-and-grouping)

## Update

```python
--8<-- "docs_src/reference/cheatsheet.py:update"
```

## Delete

```python
--8<-- "docs_src/reference/cheatsheet.py:delete"
```

## Relations

```python
--8<-- "docs_src/reference/cheatsheet.py:relations"
```

A loop over the results of one query loads a relation for all of them with one query (sibling loading), so it does not cause N+1 queries. [Relations](relations-and-batching.md)

## Many-to-many

```python
--8<-- "docs_src/reference/cheatsheet.py:many_to_many"
```

## Transactions

```python
--8<-- "docs_src/reference/cheatsheet.py:transaction"
```

## Unit of Work

```python
--8<-- "docs_src/reference/cheatsheet.py:unit_of_work"
```

[Transactions and the Unit of Work](unit-of-work.md)

## Soft deletes

```python
--8<-- "docs_src/reference/cheatsheet.py:soft_delete"
```

## Raw SQL

```python
--8<-- "docs_src/reference/cheatsheet.py:raw"
```

Write `?` placeholders on every database, and pass values as parameters.

## Factories

```python
--8<-- "docs_src/reference/cheatsheet.py:factories"
```

`await AuthorFactory.create()`, `create_many(n)`, `make()` (not saved). [Seeders and factories](migrations-cli.md#seeders-and-factories)

## Pydantic schemas

```python
--8<-- "docs_src/reference/cheatsheet.py:pydantic"
```

## FastAPI

```python
--8<-- "docs_src/tutorial/blog/main.py:app"
```

```python
--8<-- "docs_src/tutorial/blog/main.py:update"
```

`setup()` gives every request its own Unit of Work, committed before the response. [Web frameworks](web-frameworks.md) · [Tutorial chapter 8](tutorial/08-web-api.md)
