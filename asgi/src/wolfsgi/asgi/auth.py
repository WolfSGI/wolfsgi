"""The authenticators of wolf, for sources that are async.

An action of a source is async or not. A sync one runs in a thread, as a view
does: those that exist can be used as they are. An async one receives the
request of its source::

    class FetchAccount(SourceAction):
        __protocols__ = (Getter,)

        async def get(self, uid):
            request = self.source.bindings["request"]
            sqlsession = await request.aget(AsyncSession)
            return await sqlsession.get(Account, uid)
"""
import structlog
from authsources.authenticator import Authenticator
from authsources.identity import User
from authsources.protocols import Challenge, Getter, Preflight
from http_session import Session
from wolfsgi.core.services import auth
from wolfsgi.asgi.request import Request
from wolfsgi.asgi.threads import as_async


logger = structlog.get_logger("wolfsgi.asgi.auth")


class BaseAuthenticator(auth.BaseAuthenticator):

    def install(self, application):

        async def find_user(svcs_container) -> User | None:
            return await self.identify(svcs_container.get(Request))

        application.services.register_value(Authenticator, self)
        application.services.register_factory(User, find_user)

    async def challenge(
            self, request: Request, credentials: dict
    ) -> tuple[str, User] | tuple[None, None]:
        for source_id, source in self.sources.items():
            if Challenge in source:
                action = source.bind(request=request)[Challenge]
                user = await as_async(action.challenge)(credentials)
                if user is not None:
                    return source_id, user
        return None, None

    async def identify(self, request: Request) -> User | None:
        for source in self.sources.values():
            if Preflight in source:
                action = source.bind(request=request)[Preflight]
                user = await as_async(action.preflight)(request)
                if user is not None:
                    return user

        info = await self.find_stored_info(request)
        if info is None:
            return None
        source = self.sources.get(info["source_id"])
        if source is None or Getter not in source:
            # The HTTP session can be older than the current configuration.
            logger.warning(f"Source {info['source_id']} can't find a user.")
            return None
        action = source.bind(request=request)[Getter]
        return await as_async(action.get)(info["user_id"])

    async def find_stored_info(self, request: Request):
        return self.get_stored_info(request)


class SessionAuthenticator(BaseAuthenticator, auth.SessionAuthenticator):
    """The user is remembered by the HTTP session, as in wolf.

    `remember` and `forget` are those of wolf: they only change the HTTP
    session, which is saved later. `challenge` has read it for `remember`.
    Before `forget`, `await request.aget(Session)` does, if nothing else did.
    """

    async def challenge(self, request, credentials):
        source_id, user = await super().challenge(request, credentials)
        if user is not None:
            await request.aget(Session)
        return source_id, user

    async def find_stored_info(self, request):
        await request.aget(Session)
        return await super().find_stored_info(request)
