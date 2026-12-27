"""Folders and documents in a SQL database, on an ASGI server.

The factories make the objects from the path, and the views are found for their
class. All of them are awaited, as their SQL queries are. `wsgi/traject` does
the same for a site with pages.
"""
import tempfile
from pathlib import Path
from uuid import uuid4
from kettu.datastructures import Data
from kettu.exceptions import HTTPError
from sqlalchemy.orm import registry
from sqlmodel import Field, SQLModel, select
from wolfsgi.asgi import Application, Request, Response
from wolfsgi.asgi.decorators import ondemand, responds
from wolfsgi.asgi.traject import ContextRegistry, TrajectResolver, ViewRegistry
from wolfsgi.core import formats
from wolfsgi.sql.asyncio import AsyncSession, AsyncSQLDatabase


# Its own tables, beside those of the other examples.
sql_registry = registry()


class Model(SQLModel, registry=sql_registry):
    """The parent of the tables."""


def new_id() -> str:
    return uuid4().hex


class Folder(Model, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    name: str


class Document(Model, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    title: str
    text: str
    folder_id: str = Field(foreign_key="folder.id")


# From the path to an object. Without any object, the answer is a 404.

contexts = ContextRegistry()


@contexts.register(Application, "/folders/{folder_id}")
async def get_folder(
        request: Request, root: Application, *,
        folder_id: str) -> Folder | None:
    sqlsession = await request.aget(AsyncSession)
    return await sqlsession.get(Folder, folder_id)


@contexts.register(Folder, "/documents/{document_id}")
async def get_document(
        request: Request, folder: Folder, *,
        document_id: str) -> Document | None:
    """The folder was found first: a document is only seen in its own."""
    sqlsession = await request.aget(AsyncSession)
    found = await sqlsession.exec(select(Document).where(
        Document.id == document_id, Document.folder_id == folder.id))
    return found.one_or_none()


# The views of each class. They know nothing about the path of their context.

views = ViewRegistry()


def read_texts(data: Data, *names: str) -> dict[str, str]:
    """The fields of the JSON body: all of them are needed."""
    match data.json:
        case dict(received):
            values = {name: received.get(name) for name in names}
            if all(isinstance(value, str) for value in values.values()):
                return values
    raise HTTPError(400, f"Some texts are needed: {', '.join(names)}.")


@views.register(Application, "/folders")
@responds(formats.JSON)
async def list_folders(request: Request, *, context: Application):
    sqlsession = await request.aget(AsyncSession)
    folders = await sqlsession.exec(select(Folder).order_by(Folder.name))
    return [{
        "name": folder.name,
        "url": request.url_for(
            context, "view", target=folder, folder_id=folder.id)
    } for folder in folders]


@views.register(Application, "/folders", methods=["POST"])
@ondemand
async def add_folder(
        request: Request, data: Data, sqlsession: AsyncSession, *,
        context: Application):
    folder = Folder(**read_texts(data, "name"))
    sqlsession.add(folder)
    url = request.url_for(context, "view", target=folder, folder_id=folder.id)
    return Response.json({"url": url}, status=201, headers={"Location": url})


@views.register(Folder, "/", name="view")
@responds(formats.JSON)
async def view_folder(request: Request, *, context: Folder):
    sqlsession = await request.aget(AsyncSession)
    documents = await sqlsession.exec(
        select(Document).where(Document.folder_id == context.id)
        .order_by(Document.title))
    return {
        "name": context.name,
        "documents": [{
            "title": document.title,
            "url": request.url_for(
                context, "view", target=document, document_id=document.id)
        } for document in documents]
    }


@views.register(Folder, "/documents", methods=["POST"])
@ondemand
async def add_document(
        request: Request, data: Data, sqlsession: AsyncSession, *,
        context: Folder):
    document = Document(
        folder_id=context.id, **read_texts(data, "title", "text"))
    sqlsession.add(document)
    url = request.url_for(
        context, "view", target=document, document_id=document.id)
    return Response.json({"url": url}, status=201, headers={"Location": url})


@views.register(Document, "/", name="view")
@responds(formats.JSON)
async def view_document(request: Request, *, context: Document):
    return {"title": context.title, "text": context.text}


@views.register(Document, "/", methods=["PUT"])
@responds(None, status=204)
@ondemand
async def edit_document(
        data: Data, sqlsession: AsyncSession, *, context: Document) -> None:
    """The document belongs to the SQL session, which saves its changes."""
    context.sqlmodel_update(read_texts(data, "title", "text"))
    sqlsession.add(context)


@views.register(Document, "/", methods=["DELETE"])
@responds(None, status=204)
@ondemand
async def delete_document(
        sqlsession: AsyncSession, *, context: Document) -> None:
    await sqlsession.delete(context)


folder = Path(tempfile.mkdtemp(prefix="wolf_asgi_traject_"))

app = Application(resolver=TrajectResolver(contexts=contexts, views=views))
app.use(
    AsyncSQLDatabase(
        f"sqlite+aiosqlite:///{folder / 'example.db'}",
        registries=[sql_registry]),
)
