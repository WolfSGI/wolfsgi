import typing as t
from uuid import uuid4
from http_session import Session
from authsources.authenticator import Authenticator
from authsources.source import Source
from authsources.identity import User
from wolfsgi.core.pluggability import Installable
from wolfsgi.core.request import BaseRequest


class AuthenticationInfo(t.TypedDict):
    source_id: str
    user_id: str


class BaseAuthenticator(Installable, Authenticator):

    sources: dict[str, Source]

    def __init__(self, sources: t.Mapping[str, Source] | None = None):
        self.sources = dict(sources or {})

    def get_stored_info(self, request) -> AuthenticationInfo | None:
        pass

    def forget(self, request) -> None:
        pass

    def remember(self, request, source_id: str, user: User) -> None:
        pass


class SessionAuthenticator(BaseAuthenticator):
    user_key: str

    def __init__(self, *,
                 user_key, sources: t.Mapping[str, Source] | None = None):
        self.user_key = user_key
        super().__init__(sources=sources)

    def get_stored_info(
            self, request: BaseRequest) -> AuthenticationInfo | None:
        session = request.get(Session)
        return session.get(self.user_key, None)

    def renew(self, session: Session) -> None:
        """Change the id of the HTTP session, and keep its data.

        The one that logs in may not have received its id from us, but from
        someone who would then be logged in too. The middleware removes the
        previous session.
        """
        session.sid = str(uuid4())
        session.save()

    def forget(self, request: BaseRequest) -> None:
        session = request.get(Session)
        session.clear()
        self.renew(session)
        request.services.register_local_value(User, None)

    def remember(
            self, request: BaseRequest, source_id: str, user: User) -> None:
        session = request.get(Session)
        session[self.user_key] = AuthenticationInfo(
            user_id=user.id,
            source_id=source_id
        )
        self.renew(session)
        request.services.register_local_value(User, user)
        if source_id:
            request.services.register_local_value(
                Source, self.sources[source_id])
