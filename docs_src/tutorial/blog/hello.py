import asyncio

from lunarphase import create_engine


async def main():
    async with create_engine("sqlite:///blog.db") as engine:
        rows = await engine.fetch_all("SELECT 'Hello from the database!' AS greeting")
        print(rows)
        print(rows[0]["greeting"])


asyncio.run(main())
