from lunarphase import (
    BelongsTo,
    BelongsToMany,
    BooleanField,
    ForeignKeyField,
    HasMany,
    Index,
    IntegerField,
    Model,
    StringField,
)


class Author(Model):
    name = StringField(nullable=False)
    email = StringField(nullable=False, unique=True)
    posts = HasMany(lambda: Post)


class Post(Model):
    title = StringField(nullable=False)
    body = StringField()
    published = BooleanField(default=False)
    views = IntegerField(nullable=False, default=0)
    author_id = ForeignKeyField(Author, on_delete="CASCADE", nullable=False)
    author = BelongsTo(Author)
    tags = BelongsToMany(lambda: Tag, through=lambda: PostTag)


class Tag(Model):
    name = StringField(nullable=False, unique=True)
    posts = BelongsToMany(Post, through=lambda: PostTag)


class PostTag(Model):
    __tablename__ = "post_tags"
    post_id = ForeignKeyField(Post, on_delete="CASCADE", nullable=False)
    tag_id = ForeignKeyField(Tag, on_delete="CASCADE", nullable=False)
    __indexes__ = [Index("post_id", "tag_id", unique=True)]
