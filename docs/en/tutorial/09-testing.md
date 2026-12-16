# 9. Testing and sample data

!!! abstract "In this chapter"

    - Build demo and test data with **factories**
    - Fill a database with one command using **seeders**
    - Write automated tests for the API with **pytest**
    - Give the tests a database of their own

---

## Why automated tests?

Every change to a program can break something that used to work. Checking everything by hand after each change takes long, and things get forgotten. **Automated tests** are small programs that use your code and check the results; they run in a second, as often as you like.

Tests need data, and so does development. The first half of this chapter makes that data easy to create; the second half writes the tests.

## Factories

A **factory** creates objects of one model with ready-made values, so you only write the values that matter for the case at hand. Create `factories.py`:

```python title="factories.py"
--8<-- "docs_src/tutorial/blog/factories.py"
```

- `class AuthorFactory(Factory[Author])` with `model = Author` makes a factory for authors.
- `definition(self, n)` returns the values of a new object. `n` counts 1, 2, 3, ... for each model, so `author1@example.com`, `author2@example.com` and so on never collide with the `unique` rule on `email`.
- `"author_id": AuthorFactory` means "create a new author first and use its `id`".

The program `factories_demo.py` shows what factories do. Start from an empty database with `lunarphase fresh --force`; the whole file is [further down](#the-whole-demo).

### Build without saving: `make()`

```python
--8<-- "docs_src/tutorial/blog/factories_demo.py:make"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/factories-demo.txt:1:1"
```

`make()` builds the object but does not save it, so it has no `id` yet.

### Create and save: `create()`

```python
--8<-- "docs_src/tutorial/blog/factories_demo.py:create"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/factories-demo.txt:2:3"
```

- `create()` builds **and** saves.
- Values you pass replace the ones from `definition()`: `name="Ada Lovelace"`. The other values still come from the factory.
- `make()` already used the number 1, so `create()` got 2 and 3. Every object a factory builds takes the next number, even unsaved ones.

### Many at once: `create_many()`

```python
--8<-- "docs_src/tutorial/blog/factories_demo.py:many"
```

```text title="Output"
--8<-- "docs_src/tutorial/output/factories-demo.txt:4:7"
```

- `create_many(3)` creates three posts in one transaction. Each post's definition says `"author_id": AuthorFactory`, so each one got a new author (3, 4 and 5).
- `create_many(2, author_id=ada.id)` gives the posts an author, so no new authors are created.

### The whole demo

??? example "factories_demo.py"

    ```python title="factories_demo.py"
    --8<-- "docs_src/tutorial/blog/factories_demo.py"
    ```

```bash
lunarphase fresh --force
python factories_demo.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/factories-demo.txt"
```

## Seeders

A **seeder** fills a database with data, for example so every developer on a team starts with the same demo blog. Create one with the `lunarphase` command:

```bash
lunarphase make:seeder DatabaseSeeder
```

```text title="Output"
--8<-- "docs_src/tutorial/output/make-seeder.txt"
```

```python title="seeders/database_seeder.py (generated)"
--8<-- "docs_src/tutorial/output/seeder-template.py.txt"
```

`DatabaseSeeder` is the seeder that `lunarphase db:seed` runs. In a big project it calls other seeders, one per topic; for the blog, one is enough. Replace the file's content with:

```python title="seeders/database_seeder.py"
--8<-- "docs_src/tutorial/seeders/database_seeder.py"
```

It creates three tags, then three authors with two posts each, and links every post to the first two tags. Run it:

```bash
lunarphase db:seed
```

```text title="Output"
--8<-- "docs_src/tutorial/output/db-seed.txt"
```

Seeding runs in **one transaction**: if a seeder fails halfway, everything it wrote is rolled back, and the database is as it was.

The quickest way to get a clean development database is to rebuild and seed it in one command:

```bash
lunarphase fresh --force --seed
```

```text title="Output"
--8<-- "docs_src/tutorial/output/fresh-seed.txt"
```

## Automated tests with pytest

Install the testing tools:

```bash
pip install pytest pytest-asyncio httpx
```

- **pytest** finds and runs your tests, and reports which ones fail.
- **pytest-asyncio** lets tests be `async def`, so they can use `await`.
- **httpx** sends requests to the API directly in the test, without starting a server.

Add three files to the project:

```text
blog/
├── pytest.ini
└── tests/
    ├── conftest.py
    └── test_api.py
```

### `pytest.ini`: settings

```ini title="pytest.ini"
--8<-- "docs_src/tutorial/tests_project/pytest.ini"
```

- `asyncio_mode = auto` runs every `async def` test with pytest-asyncio, without a decorator on each one.
- `asyncio_default_fixture_loop_scope = function` gives every test a fresh event loop, which is also the default; setting it avoids a warning.
- `pythonpath = .` lets tests import `main`, `models` and `factories` from the project folder.

### `tests/conftest.py`: a database for the tests

```python title="tests/conftest.py"
--8<-- "docs_src/tutorial/tests_project/tests/conftest.py"
```

- **A separate database.** Tests create and delete data freely, so they must never touch `blog.db`. `main.py` creates its engine from `LUNARPHASE_DATABASE_URL` (chapter 8), so the file sets that variable to `test.db` **before** importing `main`.
- **`@pytest.fixture` `client`.** A **fixture** is something tests ask for by name. A test with a `client` parameter gets the value this function `yield`s, and the code after `yield` runs when the test ends.
- **`MigrationRunner().fresh()`** does in code what `lunarphase fresh` does: it drops every table and runs your migrations. Every test therefore starts with empty tables that have exactly the structure your migrations create.
- **`httpx.ASGITransport(app=main.app)`** connects the client straight to the FastAPI app, so requests never go over the network.
- **`main.engine.disconnect()`** closes the database at the end of each test.

### `tests/test_api.py`: the tests

```python title="tests/test_api.py"
--8<-- "docs_src/tutorial/tests_project/tests/test_api.py"
```

Each test is an `async def` whose name starts with `test_`, and asks for the `client` fixture. Each has three parts, separated by blank lines:

1. **Arrange:** create the data the test needs, with factories.
2. **Act:** send one request.
3. **Assert:** check the response, and the database, with `assert`. If an `assert` is false, the test fails.

What the four tests check:

| Test | Checks that |
|---|---|
| `test_lists_only_published_posts` | `GET /posts` leaves out drafts |
| `test_creates_a_post` | `POST /posts` answers `201` and the post is in the database |
| `test_refuses_an_unknown_author` | an unknown `author_id` gives `404` and creates nothing |
| `test_patch_is_saved_without_save` | the request's Unit of Work saves a `PATCH` without `save()` |

### Run the tests

```bash
pytest -q
```

```text title="Output"
--8<-- "docs_src/tutorial/output/pytest.txt"
```

Each dot is a test that passed. A failing test shows an `F` instead, followed by a report with the line that failed and the values involved. `-q` (quiet) shortens the report; without it, pytest also prints your Python and plugin versions.

!!! tip "Keep database files out of git"

    `blog.db` and `test.db` are created by running the code; they do not belong in version control. Add them to `.gitignore`:

    ```text title=".gitignore"
    *.db
    ```

## Common mistakes

??? failure "`ModuleNotFoundError: No module named 'main'` when running pytest"

    pytest could not import your project's files. Check that `pytest.ini` contains `pythonpath = .` and that you run `pytest` in the `blog` folder.

??? failure "The tests deleted the data in `blog.db`"

    `main.py` was imported before `LUNARPHASE_DATABASE_URL` was set to `test.db`, so the tests used the engine of `blog.db`. In `conftest.py`, the `os.environ[...] = ...` line must come before `import main`. Restore the data with `lunarphase fresh --force --seed`.

??? failure "`async def functions are not natively supported`"

    pytest-asyncio is missing, or `asyncio_mode = auto` is not in `pytest.ini`. Install it with `pip install pytest-asyncio` and check the file.

??? failure "`UNIQUE constraint failed` in a test"

    A test passed the same value for a unique field twice, for example `AuthorFactory.create(email="a@example.com")` in a loop. Let the factory choose the value, or pass a different one each time.

## Coming from another framework?

??? tip "Coming from Laravel?"

    | Laravel | LunarPhaseORM |
    |---|---|
    | `Author::factory()->create()` | `await AuthorFactory.create()` |
    | `Author::factory()->count(3)->create()` | `await AuthorFactory.create_many(3)` |
    | `Author::factory()->make()` | `AuthorFactory.make()` |
    | `$this->faker->name()` | use [Faker](https://faker.readthedocs.io/) inside `definition()` |
    | `php artisan make:seeder`, `db:seed`, `migrate:fresh --seed` | `lunarphase make:seeder`, `db:seed`, `fresh --seed` |
    | the `RefreshDatabase` trait | a fixture that calls `MigrationRunner().fresh()` |
    | `$this->postJson('/posts', [...])` | `await client.post("/posts", json={...})` |

??? tip "Coming from Django or SQLAlchemy?"

    - **Django:** `TestCase` creates a test database for you; here a fixture does that, with your migrations. Factories work like factory_boy's, and seeders replace fixtures loaded with `loaddata`. The httpx client plays the part of the test `Client`.
    - **SQLAlchemy:** there is no built-in test setup, so projects often write session fixtures that roll back after each test. Here the fixture rebuilds the tables with your migrations, and factories create the rows.

---

**Summary:** you created demo and test data with factories (`make()`, `create()`, `create_many()`), filled the database with a seeder (`db:seed`, `fresh --seed`), and wrote API tests with pytest that run against a database of their own, rebuilt from your migrations before every test.

**Next:** [10. Going to production](10-production.md), where the blog moves from your laptop to a server.
