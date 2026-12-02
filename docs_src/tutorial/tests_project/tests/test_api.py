from factories import AuthorFactory, PostFactory
from models import Post


async def test_lists_only_published_posts(client):
    await PostFactory.create(published=False)
    published = await PostFactory.create(published=True)

    response = await client.get("/posts")

    assert response.status_code == 200
    assert [post["id"] for post in response.json()] == [published.id]


async def test_creates_a_post(client):
    author = await AuthorFactory.create()

    response = await client.post("/posts", json={"title": "Hello", "author_id": author.id})

    assert response.status_code == 201
    assert response.json()["title"] == "Hello"
    assert await Post.where(title="Hello").exists()


async def test_refuses_an_unknown_author(client):
    response = await client.post("/posts", json={"title": "Hello", "author_id": 999})

    assert response.status_code == 404
    assert not await Post.where(title="Hello").exists()


async def test_patch_is_saved_without_save(client):
    post = await PostFactory.create(published=False)

    response = await client.patch(f"/posts/{post.id}", json={"published": True})

    assert response.status_code == 200
    assert (await Post.where(id=post.id).first()).published is True
