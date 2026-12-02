# Glossary

The words these docs use, in plain language, with the place where each one is introduced.

---

**async / await**
:   Python's way of writing code that waits for slow things, such as the database, without blocking the whole program. Every database call in LunarPhaseORM is written with `await`, inside an `async def` function. ([Chapter 1](../tutorial/01-first-program.md#why-async-and-await))

**Batch** (of migrations)
:   All the migrations one `lunarphase migrate` applied. `lunarphase rollback` undoes the last batch. ([Chapter 2](../tutorial/02-models-and-migrations.md#run-the-migration))

**`CASCADE`**
:   A foreign key option: when the referenced row is deleted, the rows pointing at it are deleted too. ([Chapter 2](../tutorial/02-models-and-migrations.md#write-the-models))

**Column**
:   One kind of value in a table, such as `name` or `email`. A model's fields describe its columns.

**Commit / rollback**
:   The end of a transaction: **commit** saves all its changes, **rollback** undoes all of them. ([Chapter 7](../tutorial/07-transactions.md))

**Connection pool**
:   A few database connections kept open and reused, so queries do not wait for a new connection each time. ([Chapter 10](../tutorial/10-production.md#the-connection-pool))

**Coroutine**
:   What an `async` function returns when it is called without `await`: a result that has not been computed yet. Seeing `<coroutine object ...>` usually means a missing `await`.

**CRUD**
:   Create, read, update, delete: the four basic operations on data. ([Chapter 3](../tutorial/03-crud.md))

**Dialect**
:   The variant of SQL a database speaks. SQLite, PostgreSQL and MySQL differ in details, so LunarPhaseORM writes the SQL for each one. ([Database differences](../database-differences.md))

**Dirty**
:   An object whose attributes changed since it was loaded or saved. `save()` writes only the changed columns. ([Chapter 3](../tutorial/03-crud.md#update))

**Eager loading**
:   Loading a relation right away, with `with_relations()`, instead of when it is first used. ([Chapter 5](../tutorial/05-relations.md#loading-in-advance-with_relations))

**Engine**
:   The object that connects LunarPhaseORM to one database, created with `create_engine(url)`. ([Chapter 1](../tutorial/01-first-program.md#what-just-happened))

**Factory**
:   A class that creates objects of a model with ready-made values, for tests and demo data. ([Chapter 9](../tutorial/09-testing.md#factories))

**Field**
:   An attribute of a model that is stored in a column, such as `name = StringField()`.

**Fixture** (pytest)
:   Something a test asks for by name, such as a client connected to a test database. ([Chapter 9](../tutorial/09-testing.md#testsconftestpy-a-database-for-the-tests))

**Foreign key**
:   A column that holds the primary key of a row in another table, such as `author_id`. The database refuses values that point nowhere. ([Chapter 2](../tutorial/02-models-and-migrations.md#write-the-models))

**Hydration**
:   Turning rows returned by the database into model objects.

**Identity map**
:   Inside a Unit of Work, the guarantee that one row is always the same Python object. ([Chapter 7](../tutorial/07-transactions.md#one-object-per-row))

**Index**
:   A structure that lets the database find rows by a column quickly. A **unique** index also forbids duplicate values.

**Lazy loading**
:   Loading a relation only when it is used, with `await post.author`.

**Link table** (pivot table)
:   A table whose rows connect two other tables, needed for many-to-many relations, such as `post_tags`. ([Chapter 6](../tutorial/06-changing-models.md#what-we-are-adding))

**Many-to-many**
:   A relation where each side can have many of the other, such as posts and tags. ([Chapter 6](../tutorial/06-changing-models.md))

**Migration**
:   A file with the SQL that changes the structure of the database, and the SQL that undoes it. ([Chapter 2](../tutorial/02-models-and-migrations.md#what-is-a-migration))

**Model**
:   A Python class that describes a table; its objects are the table's rows. ([Chapter 2](../tutorial/02-models-and-migrations.md#what-is-a-model))

**N+1 problem**
:   One query for a list, then one more query for each item of it. LunarPhaseORM avoids it with sibling loading. ([Chapter 5](../tutorial/05-relations.md#the-n1-problem-and-why-you-dont-have-it))

**`NULL` / nullable**
:   `NULL` is the database's "no value". A **nullable** column may contain it; `nullable=False` makes a value required.

**ORM**
:   Object-Relational Mapper: a library that lets you work with database rows as objects of your programming language. ([Home](../index.md))

**Placeholder**
:   A `?` (or `$1`, `%s`) in SQL that stands for a value sent separately, which prevents SQL injection. ([Chapter 3](../tutorial/03-crud.md#update))

**Primary key**
:   The column that identifies each row, normally `id`, given by the database.

**Query**
:   A question to the database. In LunarPhaseORM, an object built with `where()`, `order_by()` and so on, which runs when you `await` it. ([Chapter 4](../tutorial/04-finding-data.md))

**Read replica**
:   A copy of the database that follows the main one and answers reads. ([Chapter 10](../tutorial/10-production.md#when-you-grow-read-replicas))

**Relation**
:   A link between models, such as a post's author or an author's posts. ([Chapter 5](../tutorial/05-relations.md))

**Row**
:   One record of a table, such as one author.

**Savepoint**
:   A point inside a transaction that can be rolled back to on its own; a transaction inside another one creates it.

**Schema**
:   The structure of a database: its tables, columns, indexes and foreign keys.

**Seeder**
:   A class that fills a database with data, run with `lunarphase db:seed`. ([Chapter 9](../tutorial/09-testing.md#seeders))

**Sibling loading**
:   When a relation is used on one object of a query result, loading it for all objects of that result with one query. ([Chapter 5](../tutorial/05-relations.md#the-n1-problem-and-why-you-dont-have-it))

**SQL**
:   The language databases understand. LunarPhaseORM writes it for you.

**SQL injection**
:   A security hole where user input is mistaken for SQL. Placeholders prevent it.

**Table**
:   A named collection of rows with the same columns, like a spreadsheet.

**Transaction**
:   A group of statements that are saved together or not at all. ([Chapter 7](../tutorial/07-transactions.md))

**Unit of Work**
:   An object that tracks the objects you load and change, and saves every change in one transaction at the end. ([Chapter 7](../tutorial/07-transactions.md#the-unit-of-work-saving-for-you))
