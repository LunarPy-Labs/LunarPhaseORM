"""Model.to_pydantic(): Pydantic v2 schemas generated from models."""
from datetime import datetime
from typing import List, Optional

import pytest
import pytest_asyncio

pydantic = pytest.importorskip("pydantic")

from lunarphase import (  # noqa: E402
    BooleanField,
    DateTimeField,
    FloatField,
    HasMany,
    IntegerField,
    JSONField,
    Model,
    SoftDeletes,
    StringField,
    create_engine,
)
from lunarphase.migrations.diff import MigrationDiff  # noqa: E402


class PdAuthor(Model):
    __tablename__ = "pd_authors"
    name = StringField(nullable=False)
    email = StringField()
    age = IntegerField(default=18)
    score = FloatField()
    active = BooleanField(nullable=False, default=True)
    joined = DateTimeField(default=lambda: datetime(2026, 1, 1))
    tags = JSONField(default=[])
    posts = HasMany(lambda: PdPost, foreign_key="author_id")


class PdPost(Model):
    __tablename__ = "pd_posts"
    title = StringField(nullable=False)
    author_id = IntegerField()


class PdNote(SoftDeletes):
    __tablename__ = "pd_notes"
    body = StringField()


class PdCountry(Model):
    __tablename__ = "pd_countries"
    code = StringField(primary_key=True)  # not auto-increment: clients send it
    name = StringField(nullable=False)


@pytest_asyncio.fixture
async def engine():
    engine = create_engine("sqlite:///:memory:")
    for sql in (await MigrationDiff.generate_diff([PdAuthor, PdPost, PdCountry]))[0]:
        await engine.execute(sql)
    yield engine
    await engine.disconnect()


def properties(schema):
    return schema.model_json_schema()["properties"]


def test_read_schema_fields_types_and_defaults():
    schema = PdAuthor.to_pydantic()
    assert schema.__name__ == "PdAuthor"
    assert list(schema.model_fields) == ["id", "name", "email", "age", "score", "active", "joined", "tags"]
    fields = schema.model_fields
    assert fields["id"].is_required() and fields["id"].annotation is int
    assert fields["name"].is_required() and fields["name"].annotation is str
    assert fields["email"].default is None and fields["email"].annotation == Optional[str]
    assert fields["age"].default == 18
    assert fields["active"].default is True
    assert "posts" not in fields  # relations are not columns

    props = properties(schema)
    assert props["name"] == {"maxLength": 255, "title": "Name", "type": "string"}
    assert {t["type"] for t in props["score"]["anyOf"]} == {"number", "null"}
    assert {t.get("format") for t in props["joined"]["anyOf"]} >= {"date-time"}


def test_defaults_are_fresh_per_validation():
    schema = PdAuthor.to_pydantic("create")
    first, second = schema(name="a"), schema(name="b")
    assert first.tags == [] and first.tags is not second.tags
    assert first.joined == datetime(2026, 1, 1)


def test_create_schema_leaves_out_generated_keys_only():
    author_create = PdAuthor.to_pydantic("create")
    assert author_create.__name__ == "PdAuthorCreate"
    assert "id" not in author_create.model_fields
    with pytest.raises(pydantic.ValidationError):
        author_create()  # name is required
    with pytest.raises(pydantic.ValidationError, match="at most 255"):
        author_create(name="x" * 256)

    country_create = PdCountry.to_pydantic("create")
    assert country_create.model_fields["code"].is_required()  # a natural key is client-supplied


def test_update_schema_is_partial_and_rejects_null_for_required_columns():
    author_update = PdAuthor.to_pydantic("update")
    assert author_update.__name__ == "PdAuthorUpdate"
    assert "id" not in author_update.model_fields
    assert all(not f.is_required() for f in author_update.model_fields.values())

    body = author_update(age=40, email=None)
    assert body.model_dump(exclude_unset=True) == {"age": 40, "email": None}
    with pytest.raises(pydantic.ValidationError):
        author_update(name=None)  # NOT NULL column
    with pytest.raises(pydantic.ValidationError):
        author_update(active=None)
    assert author_update().model_dump(exclude_unset=True) == {}


def test_include_exclude_name_and_caching():
    assert PdAuthor.to_pydantic() is PdAuthor.to_pydantic()
    assert PdAuthor.to_pydantic("create") is not PdAuthor.to_pydantic()
    public = PdAuthor.to_pydantic(name="PdAuthorPublic", include=["id", "name"])
    assert public.__name__ == "PdAuthorPublic"
    assert list(public.model_fields) == ["id", "name"]
    assert list(PdAuthor.to_pydantic(exclude="email").model_fields) == [
        "id", "name", "age", "score", "active", "joined", "tags"]
    assert PdAuthor.to_pydantic(exclude=("email",)) is PdAuthor.to_pydantic(exclude=["email"])

    with pytest.raises(ValueError, match="no field"):
        PdAuthor.to_pydantic(include=["nope"])
    with pytest.raises(ValueError, match="no field"):
        PdAuthor.to_pydantic(exclude=["posts"])
    with pytest.raises(ValueError, match="mode"):
        PdAuthor.to_pydantic("delete")


@pytest.mark.asyncio
async def test_round_trip_with_the_database(engine):
    author_create = PdAuthor.to_pydantic("create")
    author_read = PdAuthor.to_pydantic()
    author_update = PdAuthor.to_pydantic("update")

    body = author_create.model_validate({"name": "Ada", "score": 9, "tags": ["x"], "active": "true"})
    author = await PdAuthor.create(**body.model_dump())
    assert author.score == 9.0 and author.active is True

    loaded = await PdAuthor.where(id=author.id).first()
    out = author_read.model_validate(loaded)  # from attributes, no dict needed
    assert out.model_dump() == {
        "id": author.id, "name": "Ada", "email": None, "age": 18, "score": 9.0, "active": True,
        "joined": datetime(2026, 1, 1), "tags": ["x"],
    }

    patch = author_update.model_validate({"email": "ada@example.com"})
    for key, value in patch.model_dump(exclude_unset=True).items():
        setattr(loaded, key, value)
    await loaded.save()
    again = await PdAuthor.where(id=author.id).first()
    assert again.email == "ada@example.com" and again.age == 18

    many = pydantic.TypeAdapter(List[author_read]).validate_python(await PdAuthor.all())
    assert [a.name for a in many] == ["Ada"]


def test_field_name_cannot_hide_to_pydantic():
    with pytest.raises(TypeError, match="to_pydantic"):
        class PdBad(Model):
            __tablename__ = "pd_bad"
            to_pydantic = StringField()


def test_soft_delete_column_only_in_read_schemas():
    assert "deleted_at" in properties(PdNote.to_pydantic())
    assert set(properties(PdNote.to_pydantic("create"))) == {"body"}
    assert set(properties(PdNote.to_pydantic("update"))) == {"body"}
    restore = PdNote.to_pydantic("update", name="PdNoteRestore", include=["deleted_at"])
    assert set(properties(restore)) == {"deleted_at"}
