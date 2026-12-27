import strawberry
from graphql import GraphQLError
from sqlalchemy.exc import IntegrityError
from sqlmodel import select
from . import models
from .database import Database


def get_database(info: strawberry.Info) -> Database:
    return info.context["database"]


@strawberry.type
class Person:
    id: int
    email: str
    name: str | None
    age: int

    @strawberry.field
    async def documents(self, info: strawberry.Info) -> list["Document"]:
        found = await get_database(info).find(
            select(models.Document).where(
                models.Document.author_id == self.id))
        return [Document.from_instance(doc) for doc in found]

    @classmethod
    def from_instance(cls, instance: models.Person):
        return cls(
            id=instance.id,
            email=instance.email,
            name=instance.name,
            age=instance.age
        )


@strawberry.type
class Document:
    id: int
    title: str
    text: str
    category: str

    author_id: strawberry.Private[int]

    @strawberry.field
    async def author(self, info: strawberry.Info) -> Person:
        return Person.from_instance(
            await get_database(info).get(models.Person, self.author_id))

    @classmethod
    def from_instance(cls, instance: models.Document):
        return cls(
            id=instance.id,
            title=instance.title,
            text=instance.text,
            category=instance.category,
            author_id=instance.author_id
        )


@strawberry.type
class AuthorQuery:

    @strawberry.field
    async def authors(self, info: strawberry.Info) -> list[Person]:
        found = await get_database(info).find(select(models.Person))
        return [Person.from_instance(author) for author in found]


@strawberry.type
class AuthorMutation:

    @strawberry.mutation
    async def add_author(
            self, info: strawberry.Info, email: str, name: str | None, age: int
    ) -> Person:
        author = models.Person(name=name, email=email, age=age)
        try:
            await get_database(info).add(author)
        except IntegrityError as exc:
            raise GraphQLError("This email is already used.") from exc
        return Person.from_instance(author)


@strawberry.type
class DocumentQuery:

    @strawberry.field
    async def documents(
            self, info: strawberry.Info, category: str | None
    ) -> list[Document]:
        statement = select(models.Document)
        if category:
            statement = statement.where(models.Document.category == category)
        found = await get_database(info).find(statement)
        return [Document.from_instance(doc) for doc in found]


@strawberry.type
class DocumentMutation:

    @strawberry.mutation
    async def add_document(
            self, info: strawberry.Info,
            author_id: int,
            title: str,
            text: str,
            category: str
    ) -> Document:
        document = models.Document(
            author_id=author_id,
            title=title,
            text=text,
            category=category
        )
        await get_database(info).add(document)
        return Document.from_instance(document)
