from sqlmodel import Field, SQLModel
from sqlalchemy.orm import registry


sql_registry = registry()


class GQLModel(SQLModel, registry=sql_registry):
    pass


# Without any `Relationship`: reading an attribute can't wait for the database.
# The resolvers make these queries.

class Person(GQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(unique=True)
    name: str | None = None
    age: int


class Document(GQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    title: str
    text: str
    category: str
    author_id: int = Field(foreign_key="person.id")
