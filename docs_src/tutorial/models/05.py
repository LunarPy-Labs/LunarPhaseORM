from lunarphase import BelongsTo, BooleanField, ForeignKeyField, HasMany, Model, StringField


class Author(Model):
    name = StringField(nullable=False)
    email = StringField(nullable=False, unique=True)
    posts = HasMany(lambda: Post)


class Post(Model):
    title = StringField(nullable=False)
    body = StringField()
    published = BooleanField(default=False)
    author_id = ForeignKeyField(Author, on_delete="CASCADE", nullable=False)
    author = BelongsTo(Author)
