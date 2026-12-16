# 8. A web API with FastAPI

!!! abstract "In this chapter"

    - What a web API is
    - Build an API for posts: list, read, create, change and delete
    - Generate the request and response formats from your models
    - How every request gets its own Unit of Work
    - Try the API in your browser

---

## What is a web API?

A **web API** lets other programs, such as a mobile app or the JavaScript of a website, read and change your data over the internet. They send **requests** and get **responses**.

A request has a **method**, which says what to do, and a **path**, which says what to do it to:

| Method | Meaning | Example |
|---|---|---|
| `GET` | read | `GET /posts/1`: the post with id 1 |
| `POST` | create | `POST /posts`: a new post |
| `PATCH` | change part of something | `PATCH /posts/7`: change post 7 |
| `DELETE` | delete | `DELETE /posts/7` |

A response has a **status code** and usually a **body** in JSON, a text format for data:

| Status | Meaning |
|---|---|
| `200` OK | here is what you asked for |
| `201` Created | the new item was created |
| `204` No Content | done; nothing to send back |
| `404` Not Found | no such item |
| `422` Unprocessable Content | the data you sent is invalid |
| `500` Internal Server Error | the server failed; its terminal shows the error |

## Install FastAPI and Uvicorn

```bash
pip install "lunarphase-orm[fastapi]" uvicorn
```

**FastAPI** is the web framework you write the API with. **Uvicorn** is the server that runs it.

## Prepare the data

The API uses `blog.db`. Start from the sample data:

```bash
lunarphase fresh --force
python sample_data.py
```

```text title="Output"
--8<-- "docs_src/tutorial/output/sample-data.txt"
```

## The program

Create `main.py`. We go through it part by part; the whole file is [further down](#the-whole-program).

### Request and response formats

```python
--8<-- "docs_src/tutorial/blog/main.py:schemas"
```

FastAPI describes the data it accepts and returns with **Pydantic** classes. `to_pydantic()` generates them from your model, so you do not write the fields twice:

| Class | Used for | Fields |
|---|---|---|
| `PostOut` | responses | `id`, `title`, `body`, `published`, `views`, `author_id` |
| `PostIn` | creating | the same without `id`, which the database assigns; `title` and `author_id` are required |
| `PostPatch` | changing | the same, all optional, so a client sends only what changes |

Relations such as `author` and `tags` are not fields, so they are not included.

### The application

```python
--8<-- "docs_src/tutorial/blog/main.py:app"
```

The engine reads the database URL from the same environment variable the `lunarphase` command uses, `LUNARPHASE_DATABASE_URL`, and falls back to `blog.db`. One setting then points both the API and the command at the same database; chapters 9 and 10 rely on that.

`setup(app, engine)` connects LunarPhaseORM to FastAPI:

- it opens the database connection when the server starts and closes it when the server stops;
- it gives **every request its own Unit of Work**, like the one in the previous chapter, and commits it before the response is sent.

### List the published posts

```python
--8<-- "docs_src/tutorial/blog/main.py:list"
```

`@app.get("/posts")` connects the function to `GET /posts`. The `page` parameter comes from the address (`/posts?page=2`) and defaults to 1. `response_model=List[PostOut]` tells FastAPI to send a list of posts in the `PostOut` format.

### Read one post

```python
--8<-- "docs_src/tutorial/blog/main.py:get"
```

`{post_id}` in the path becomes the `post_id` parameter, converted to an `int` for you. `get_or_404()` returns the post with that primary key, or stops the request with a `404` response when there is none.

### Create a post

```python
--8<-- "docs_src/tutorial/blog/main.py:create"
```

- `body: PostIn` makes FastAPI read the request's JSON and check it against `PostIn`. Invalid data never reaches your function: the client gets a `422` with an explanation.
- `get_or_404(Author, body.author_id)` answers `404` for an author that does not exist. Without it, the database would refuse the foreign key and the client would get a `500`.
- `Post.create()` inserts the row immediately, so the response can include the new `id`.

### Change a post

```python
--8<-- "docs_src/tutorial/blog/main.py:update"
```

- `exclude_unset=True` keeps only the fields the client actually sent, so `{"published": true}` changes `published` and nothing else.
- There is **no `save()`**. The post was loaded during the request, so the request's Unit of Work tracks it and saves the change before the response is sent.

### Delete a post

```python
--8<-- "docs_src/tutorial/blog/main.py:delete"
```

`uow: UnitOfWorkDep` gives the function the request's Unit of Work. `register_deleted()` marks the post, and it is deleted when the request commits. `status_code=204` means the response has no body.

## Run the server

```bash
uvicorn main:app --reload
```

```text title="Output (shortened)"
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
INFO:     Application startup complete.
```

- `main:app` means "the `app` object in `main.py`".
- `--reload` restarts the server whenever you save a file.
- Stop it with ++ctrl+c++.

## Try it in your browser

Open **<http://127.0.0.1:8000/docs>**. FastAPI built this page from your code: it lists every path with its parameters and formats.

To send a request, click a path, then **Try it out**, fill in the parameters or the body, and click **Execute**. Below are the requests to try, in this order, with the status code and body you should see.

**1. Read post 1:** `GET /posts/1`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:1:1"
```

**2. Read a post that does not exist:** `GET /posts/99`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:2:2"
```

**3. Create a post:** `POST /posts` with the body `{"title": "Hello, API", "author_id": 1}`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:3:3"
```

The database gave it `id` 7, and the defaults filled in `published` and `views`.

**4. Create a post for an author who does not exist:** `POST /posts` with `{"title": "Nobody wrote this", "author_id": 99}`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:4:4"
```

**5. Create a post without a title:** `POST /posts` with `{"author_id": 1}`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:5:5"
```

The body (not shown here) explains that `title` is missing.

**6. Publish the new post:** `PATCH /posts/7` with `{"published": true}`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:6:6"
```

**7. List the published posts:** `GET /posts`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:7:7"
```

Post 7 is in the list, so the change from step 6 was saved without any `save()`.

**8. Delete it:** `DELETE /posts/7`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:8:8"
```

**9. Read it again:** `GET /posts/7`

```text
--8<-- "docs_src/tutorial/output/api-calls.txt:9:9"
```

??? tip "Prefer the terminal? Use curl"

    On macOS and Linux (on Windows, the `/docs` page is easier):

    ```bash
    curl http://127.0.0.1:8000/posts/1
    curl -X POST http://127.0.0.1:8000/posts -H "Content-Type: application/json" -d '{"title": "Hello, API", "author_id": 1}'
    curl -X PATCH http://127.0.0.1:8000/posts/7 -H "Content-Type: application/json" -d '{"published": true}'
    curl -X DELETE http://127.0.0.1:8000/posts/7
    ```

    curl prints the body. Add `-i` to see the status code and headers too.

## What happens during a request

```text
request arrives ──▶ setup() opens a Unit of Work for this request
                    your function runs: it loads, creates, changes, deletes
                    the Unit of Work saves every change in one transaction
response sent   ◀── only after the commit succeeded
```

- The Unit of Work commits only for successful responses (status codes below 400). If your function raises an error, such as the `404` from `get_or_404()`, the changes it tracked are discarded.
- `create()` and `save()` write immediately, also during a request; that is why the response to step 3 already had an `id`. Such a row stays even if the request fails later. To insert a row only when the whole request succeeds, register it instead: `uow.register_new(Post(...))`.
- If the commit itself fails, the client receives a `500` instead of a success response for data that was never saved.

## The whole program

??? example "main.py"

    ```python title="main.py"
    --8<-- "docs_src/tutorial/blog/main.py"
    ```

## Common mistakes

??? failure "`ModuleNotFoundError: No module named 'fastapi'`"

    FastAPI is not installed in the active virtual environment. Activate it (chapter 1) and run `pip install "lunarphase-orm[fastapi]" uvicorn`.

??? failure "`error while attempting to bind on address ... address already in use`"

    Another program already uses port 8000, perhaps another Uvicorn you forgot to stop. Stop it, or use another port: `uvicorn main:app --reload --port 8001`.

??? failure "The API answers `500 Internal Server Error`"

    The terminal running Uvicorn shows the error. A common cause is a database that was not migrated (`no such table`); run `lunarphase migrate`.

??? failure "A change made in a request was not saved"

    Only objects loaded **during** the request are tracked. Load objects inside the endpoint function; do not keep them in global variables between requests.

## Coming from another framework?

??? tip "Coming from Laravel?"

    | Laravel | LunarPhaseORM + FastAPI |
    |---|---|
    | `Route::get('/posts/{id}', ...)` and a controller | `@app.get("/posts/{post_id}")` on a function |
    | Form Request validation | the `PostIn` / `PostPatch` schemas from `to_pydantic()` |
    | API Resources | `response_model=PostOut` |
    | `Post::findOrFail($id)` | `await get_or_404(Post, post_id)` |
    | `php artisan serve` | `uvicorn main:app --reload` |

    Laravel does not wrap a request in a transaction by itself. Here, every request is one Unit of Work that commits before the response.

??? tip "Coming from Django or SQLAlchemy?"

    - **Django:** the generated schemas replace Django REST Framework serializers, and `get_or_404()` is `get_object_or_404()`. The per-request Unit of Work resembles `ATOMIC_REQUESTS = True`, and also saves changed objects for you.
    - **SQLAlchemy:** instead of a `Depends(get_session)` dependency and a `commit()` in every endpoint, `setup()` handles the session-like Unit of Work for all requests. Like SQLModel, the model gives you the schemas.

---

**Summary:** you built a FastAPI application whose schemas come from your model, read rows with `get_or_404()`, created and validated new ones, changed rows without calling `save()` thanks to the per-request Unit of Work, deleted rows with `register_deleted()`, and tried everything from the browser.

**Next:** [9. Testing and sample data](09-testing.md), where the API gets automated tests. For Litestar, Sanic, Starlette and more options, see [Web frameworks](../web-frameworks.md).
