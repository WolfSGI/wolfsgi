import httpx
import pytest
import sqlite3
from contextlib import asynccontextmanager
from email.message import EmailMessage
from kettu.exceptions import HTTPError
from sqlalchemy.exc import (
    InvalidRequestError, OperationalError, StatementError)
from sqlalchemy.orm import selectinload
from sqlmodel import Field, Relationship, SQLModel, select
from wolfsgi.asgi import Response, Application
from wolfsgi.core.services.post import Mailman, PostOffice
from wolfsgi.asgi.lifespan import running
from wolfsgi.sql.asyncio import AsyncSession, AsyncSQLDatabase


pytestmark = pytest.mark.anyio


class Team(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    heroes: list["Member"] = Relationship(back_populates="team")


class Member(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    team_id: int | None = Field(default=None, foreign_key="team.id")
    team: Team | None = Relationship(back_populates="heroes")


@asynccontextmanager
async def serving(tmp_path, *components):
    """An application and its client, between the start and the end."""
    app = Application()
    db = AsyncSQLDatabase(f"sqlite+aiosqlite:///{tmp_path / 'database.db'}")
    app.use(db, *components)
    async with running(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test") as client:
        yield app, db, client
        assert db.engine.pool.checkedout() == 0


async def names(db):
    async with db.sqlsession() as sqlsession:
        return list(await sqlsession.exec(select(Member.name)))


@pytest.mark.parametrize("result, status, saved", [
    (None, 200, ["Zorro"]),
    (RuntimeError("A mistake."), 500, []),
    (HTTPError(400), 400, []),
    # This is an answer: what the view did before is saved.
    (Response(400), 400, ["Zorro"]),
])
async def test_request(tmp_path, result, status, saved):
    async with serving(tmp_path) as (app, db, client):
        @app.resolver.router.register("/")
        async def view(request):
            (await request.aget(AsyncSession)).add(Member(name="Zorro"))
            if isinstance(result, Exception):
                raise result
            return result or Response(200)

        assert (await client.get("/")).status_code == status
        assert await names(db) == saved


async def test_refused_commit_is_not_committed_later(tmp_path):
    """SQLite keeps a transaction open when it refuses to commit it."""
    path = tmp_path / "database.db"
    db = AsyncSQLDatabase(f"sqlite+aiosqlite:///{path}?timeout=0.01")
    await db.initialize()
    async with db.sqlsession() as sqlsession:
        sqlsession.add(Member(name="Zorro"))

    # Someone else is reading.
    reader = sqlite3.connect(path)
    reader.execute("BEGIN")
    reader.execute("SELECT * FROM member").fetchone()
    with pytest.raises(OperationalError, match="locked"):
        async with db.sqlsession() as sqlsession:
            sqlsession.add(Member(name="Refused"))
    reader.close()

    async with db.sqlsession() as sqlsession:
        sqlsession.add(Member(name="Ana"))
    assert await names(db) == ["Zorro", "Ana"]
    await db.engine.dispose()


@pytest.mark.parametrize(
    "services", [(AsyncSession, Mailman), (Mailman, AsyncSession)])
@pytest.mark.parametrize("ids, status, sent", [
    ((1, 2), 200, 1),
    ((1, 1), 500, 0),  # The same primary key, twice.
])
async def test_mails_are_sent_after_the_commit(
        tmp_path, services, ids, status, sent):
    """Whatever the order. The service of the mails is the sync one of wolf."""
    office = PostOffice(
        tmp_path / "mail", lambda *args, **kwargs: EmailMessage())

    async with serving(tmp_path, office) as (app, db, client):
        @app.resolver.router.register("/")
        async def view(request):
            for service in services:
                await request.aget(service)
            request.get(AsyncSession).add_all(
                [Member(id=id, name="Zorro") for id in ids])
            request.get(Mailman).post(
                "a@test.com", ["b@test.com"], "Welcome", "Saved.")
            return Response(200)

        assert (await client.get("/")).status_code == status
        assert len(await names(db)) == (2 if sent else 0)
    assert len(office.mailbox) == sent


async def test_after_the_commit(tmp_path):
    """The objects remain readable, their SQL session doesn't."""
    async with serving(tmp_path) as (app, db, client):
        @app.resolver.router.register("/")
        async def view(request):
            sqlsession = await request.aget(AsyncSession)
            hero = Member(name="Zorro")
            sqlsession.add(hero)

            async def blocks():
                yield f"{hero.id} {hero.name}".encode()
                with pytest.raises(InvalidRequestError):
                    await sqlsession.exec(select(Member))

            return Response(200, blocks())

        assert (await client.get("/")).text == "1 Zorro"


async def test_relations(tmp_path):
    async with serving(tmp_path) as (app, db, client):
        async with db.sqlsession() as sqlsession:
            sqlsession.add(Member(name="Zorro", team=Team(id=7)))

        async with db.sqlsession() as sqlsession:
            hero = (await sqlsession.exec(select(Member))).one()
            with pytest.raises(StatementError, match="MissingGreenlet"):
                hero.team

        async with db.sqlsession() as sqlsession:
            hero = (await sqlsession.exec(
                select(Member).options(selectinload(Member.team)))).one()
            assert hero.team.id == 7
