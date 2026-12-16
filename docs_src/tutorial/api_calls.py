"""Calls the chapter 8 API in-process; tests/test_docs_examples.py compares the output.

Not part of the reader's project: the chapter shows the same requests made
from the browser (/docs) and with curl. httpx.ASGITransport plus the app's
lifespan works from Starlette 0.27 (FastAPI 0.100) to current releases.
"""
import asyncio

import httpx

from main import app


def show(response):
    print(response.status_code, response.text)


async def main():
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            show(await client.get("/posts/1"))
            show(await client.get("/posts/99"))
            show(await client.post("/posts", json={"title": "Hello, API", "author_id": 1}))
            show(await client.post("/posts", json={"title": "Nobody wrote this", "author_id": 99}))
            print((await client.post("/posts", json={"author_id": 1})).status_code)
            show(await client.patch("/posts/7", json={"published": True}))
            show(await client.get("/posts"))
            show(await client.delete("/posts/7"))
            show(await client.get("/posts/7"))


asyncio.run(main())
