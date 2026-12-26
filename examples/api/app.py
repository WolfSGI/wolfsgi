"""A small API, on an ASGI server: async and sync views, without any page."""
import asyncio
import hashlib
import secrets
import tempfile
import time
from pathlib import Path
from authsources.identity import User
from authsources.protocols import Challenge, Getter
from authsources.source import Source, SourceAction
from http_session_file import FileStore
from kettu.cors import CORSPolicy
from kettu.datastructures import Data
from kettu.exceptions import HTTPError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, func, select
from wolfsgi.asgi import (
    Application, Request, Response, WebSocketResponse, in_thread)
from wolfsgi.asgi.auth import SessionAuthenticator
from wolfsgi.asgi.decorators import ondemand, responds
from wolfsgi.core import formats
from wolfsgi.asgi.middlewares import CORS, HTTPSession, NoAnonymous
from wolfsgi.sql.asyncio import AsyncSession, AsyncSQLDatabase
from wolfsgi.sql import SQLDatabase


# The site whose pages use this API.
FRONT = "http://localhost:3000"

folder = Path(tempfile.mkdtemp(prefix="wolfsgi_api_"))


class Hero(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str


class Account(SQLModel, table=True):
    id: str = Field(primary_key=True)
    salt: bytes
    password: bytes


User.register(Account)


def hash_password(password: str, salt: bytes) -> bytes:
    """Slow on purpose: to call in a thread."""
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


class SQLAccounts(SourceAction):
    """An async source: the SQL session is the one of the request."""
    __protocols__ = (Challenge, Getter)

    async def get(self, uid: str) -> Account | None:
        request = self.source.bindings["request"]
        sqlsession = await request.aget(AsyncSession)
        return await sqlsession.get(Account, uid)

    async def challenge(self, credentials: dict) -> Account | None:
        account = await self.get(credentials["name"])
        if account is None:
            return None
        password = await in_thread(
            hash_password, credentials["password"], account.salt)
        if secrets.compare_digest(password, account.password):
            return account


app = Application(middlewares=(
    CORS(policy=CORSPolicy(
        origin=FRONT, credentials=True, allow_headers=["Content-Type"])),
    HTTPSession(
        store=FileStore(folder / "sessions", 3600),
        secret="only for this example", secure=False),
    NoAnonymous(allowed_urls={"/accounts", "/login"}),
))
authenticator = SessionAuthenticator(user_key="user", sources={
    "accounts": Source(
        title="Accounts", description="Those of the database",
        usertype=Account, actions=[SQLAccounts])})
app.use(
    authenticator,
    AsyncSQLDatabase(f"sqlite+aiosqlite:///{folder / 'example.db'}"),
    # The same database, for the sync views.
    SQLDatabase(f"sqlite:///{folder / 'example.db'}"),
)
router = app.resolver.router


@app.errors.register(IntegrityError)
def conflict(request, error):
    """The SQL commit was refused: the name is already taken, for instance."""
    return Response.error(409, "It already exists.")


def read_credentials(data: Data) -> dict[str, str]:
    match data.json:
        case {"name": str(name), "password": str(password)}:
            return {"name": name, "password": password}
    raise HTTPError(400, "A name and a password are needed.")


@router.register("/accounts", methods=["POST"])
@ondemand
async def sign_up(data: Data, sqlsession: AsyncSession):
    credentials = read_credentials(data)
    salt = secrets.token_bytes(16)
    password = await in_thread(hash_password, credentials["password"], salt)
    sqlsession.add(
        Account(id=credentials["name"], salt=salt, password=password))
    return Response(201)


@router.register("/login", methods=["POST"])
@responds(formats.JSON)
@ondemand
async def login(request: Request, data: Data):
    source_id, user = await authenticator.challenge(
        request, read_credentials(data))
    if user is None:
        raise HTTPError(401, "Unknown name or wrong password.")
    authenticator.remember(request, source_id, user)
    return {"user": user.id}


@router.register("/logout", methods=["POST"])
@responds(None, status=204)
async def logout(request) -> None:
    authenticator.forget(request)


@router.register("/heroes")
@responds(formats.JSON)
@ondemand
async def heroes(sqlsession: AsyncSession):
    found = await sqlsession.exec(select(Hero))
    return [hero.model_dump() for hero in found]


@router.register("/heroes", methods=["POST"])
@ondemand
async def add_hero(data: Data, sqlsession: AsyncSession):
    hero = Hero(name=data.json["name"])
    sqlsession.add(hero)
    await sqlsession.flush()
    return Response.json(hero.model_dump(), status=201)


@router.register("/statistics")
@responds(formats.JSON)
@ondemand
def statistics(user: User, sqlsession: Session):
    """A sync view: it runs in a thread, with a sync SQL session."""
    total = sqlsession.exec(select(func.count()).select_from(Hero)).one()
    return {"heroes": total, "user": user.id}


@router.register("/slow")
@responds(formats.JSON)
async def slow(request):
    """Many of them can wait at the same time, in a single thread."""
    await asyncio.sleep(0.1)
    return {"done": True}


@router.register("/upload", methods=["POST"])
@responds(formats.JSON)
@ondemand
async def upload(data: Data):
    return {name: getattr(value, "size", value) for name, value in data.form}


@router.register("/clock")
async def clock(request):
    async def ticks():
        while True:
            yield f"data: {time.strftime('%H:%M:%S')}\n\n".encode()
            await asyncio.sleep(1)

    return Response(
        200, ticks(), headers={"Content-Type": "text/event-stream"})


@router.register("/chat")
@ondemand
async def chat(user: User):
    async def talk(socket):
        async for message in socket:
            await socket.send(f"{user.id}: {message}")

    return WebSocketResponse(talk, origins=(FRONT,))
