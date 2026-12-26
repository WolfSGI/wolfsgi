from authsources.identity import User
from authsources.json import JSONSchema
from authsources.protocols import Challenge, Fetch
from authsources.source import Source, SourceAction, deferred
from sqlalchemy import select
from wolfsgi.sql import Session

from .models import Person


class SQLAction(SourceAction):

    @deferred
    def sqlsession(self, bindings) -> Session:
        return bindings["request"].get(Session)


class SQLLogin(SQLAction, Challenge):

    # The login form is made from it: see `login.py`.
    schema = JSONSchema({
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Login",
        "type": "object",
        "properties": {
            "username": {
                "type": "string",
                "title": "Name"
            },
            "password": {
                "type": "string",
                "title": "Password",
                "format": "password"
            }
        },
        "required": ["username", "password"]
    })

    def challenge(self, credentials: dict) -> User | None:
        username = credentials.get('username')
        password = credentials.get('password')
        p = self.sqlsession.exec(
            select(Person).where(
                Person.email == username,
                Person.password == password
            )
        ).scalar_one_or_none()
        return p


class SQLFetch(SQLAction, Fetch):

    def get(self, uid: int) -> User | None:
        return self.sqlsession.get(Person, uid)


class DBSource(Source):
    pass
