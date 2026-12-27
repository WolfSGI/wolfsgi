"""The API of `asgi/openapi`, on a WSGI server: compare the two files."""
import tempfile
from datetime import date
from pathlib import Path
from typing import Annotated, NamedTuple
from authsources.identity import User
from authsources.protocols import Preflight
from authsources.source import Source, SourceAction
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from kettu.exceptions import HTTPError
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import registry
from sqlmodel import Field as Column, Session, SQLModel, select
from wolfsgi.core.decorators import ondemand
from wolfsgi.core.resolvers.routing import RouteResolver
from wolfsgi.jwt import JWTManager, JWTService
from wolfsgi.jwt.exceptions import InvalidToken
from wolfsgi.openapi import Model, OpenAPI, validated
from wolfsgi.sql import SQLDatabase
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.auth import BaseAuthenticator
from wolfsgi.wsgi.middlewares import NoAnonymous
from wolfsgi.wsgi.rendering import formats, responds


# Its own tables, beside those of the other examples.
sql_registry = registry()


# What the clients send and receive.

class NewHero(SQLModel, registry=sql_registry):
    name: str = Column(min_length=1, unique=True)
    born: date | None = None


class HeroOut(NewHero):
    id: int


HERO = Model(type=HeroOut)


# What is stored. The notes are never sent.

class Hero(NewHero, table=True):
    id: int | None = Column(default=None, primary_key=True)
    notes: str = "secret"


# What a column can hold: a larger number would be a 500.
type Id = Annotated[int, Field(ge=1, lt=2**63)]


class Paging(BaseModel):
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0, lt=2**63)


class Token(BaseModel):
    token: str


class Client(NamedTuple):
    id: str


User.register(Client)


class Bearer(SourceAction, Preflight):

    def preflight(self, request):
        kind, _, token = request.headers.get(
            "Authorization", "").partition(" ")
        if kind.lower() != "bearer":
            return None
        try:
            data = request.get(JWTManager).verify_token(token)
        except InvalidToken:
            return None
        return Client(data["user"])


def make_keys(folder: Path) -> JWTService:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private, public = folder / "jwt.priv", folder / "jwt.pub"
    private.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    public.write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo))
    return JWTService(private_key=private, public_key=public)


def create_app() -> Application:
    folder = Path(tempfile.mkdtemp(prefix="wolf_wsgi_openapi_"))
    app = Application(resolver=RouteResolver(), middlewares=(
        NoAnonymous(
            allowed_urls={"/token", "/openapi.json", "/docs"},
            challenge="Bearer"),))
    app.use(
        make_keys(folder),
        BaseAuthenticator(sources={"token": Source(
            title="Token", description="A signed token",
            usertype=Client, actions=[Bearer])}),
        SQLDatabase(
            f"sqlite:///{folder / 'heroes.db'}",
            registries=[sql_registry]),
        OpenAPI(
            title="Heroes", version="1.0", docs="/docs",
            security={"jwt": {
                "type": "http", "scheme": "bearer", "bearerFormat": "JWT"}}),
    )
    route = app.resolver.router.register

    @app.errors.register(IntegrityError)
    def conflict(request, error):
        return Response.error(409, "It already exists.")

    @route("/token", methods=["POST"])
    @responds(Model, type=Token)
    @ondemand
    def get_token(manager: JWTManager) -> Token:
        """A token for anyone: this is an example."""
        return Token(token=manager.get_token({"user": "ana"}))

    @route("/heroes")
    @responds(Model, type=list[HeroOut])
    @validated
    @ondemand
    def list_heroes(
            paging: Paging,
            sqlsession: Session,
            name: list[str] | None = None) -> list[Hero]:
        """The heroes, by name.

        Several names can be given: `?name=Ana&name=Zorro`.
        """
        query = select(Hero).order_by(Hero.name)
        if name:
            query = query.where(Hero.name.in_(name))
        return sqlsession.exec(
            query.limit(paging.limit).offset(paging.offset)).all()

    @route("/heroes", methods=["POST"])
    @responds(Model, type=HeroOut, status=201,
              responses={409: "This name is taken."})
    @validated
    @ondemand
    def add_hero(new: NewHero, sqlsession: Session) -> Hero:
        """Add a hero."""
        hero = Hero.model_validate(new)
        sqlsession.add(hero)
        sqlsession.flush()
        return hero

    @route("/heroes/{hero_id:digit}", methods=["PUT"])
    @responds(Model, type=HeroOut, status=201, responses={
        200: HeroOut, 409: "This name is taken."})
    @validated
    @ondemand
    def put_hero(
            hero_id: Id, new: NewHero, sqlsession: Session
    ) -> Hero | Response:
        """Add a hero, or replace it."""
        hero = sqlsession.get(Hero, hero_id)
        if hero is None:
            hero = Hero.model_validate(new, update={"id": hero_id})
            sqlsession.add(hero)
            sqlsession.flush()
            return hero
        hero.sqlmodel_update(new.model_dump())
        sqlsession.flush()
        return Response(
            200, HERO.serialize(hero), {"Content-Type": "application/json"})

    @route("/heroes/{hero_id:digit}", methods=["DELETE"])
    @responds(None, status=204, responses={404: "Unknown hero."})
    @validated
    @ondemand
    def delete_hero(hero_id: Id, sqlsession: Session) -> None:
        """Delete a hero."""
        hero = sqlsession.get(Hero, hero_id)
        if hero is None:
            raise HTTPError(404)
        sqlsession.delete(hero)

    @route("/heroes.csv")
    @responds(formats.CSV, columns=("id", "name", "born"))
    @ondemand
    def export(sqlsession: Session) -> list[dict]:
        """All the heroes, for a spreadsheet."""
        found = sqlsession.exec(select(Hero))
        return [hero.model_dump() for hero in found]

    @route("/heroes/{hero_id:digit}")
    @responds(Model, type=HeroOut, responses={404: "Unknown hero."})
    @validated
    @ondemand
    def get_hero(hero_id: Id, sqlsession: Session) -> Hero:
        """A single hero."""
        hero = sqlsession.get(Hero, hero_id)
        if hero is None:
            raise HTTPError(404)
        return hero

    return app
