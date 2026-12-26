"""The middlewares of wolf that an API needs, around async handlers."""
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from authsources.identity import User
from kettu.exceptions import HTTPError
from kettu.response import ResponseHeaders
from wolfsgi.core.errors import ERROR_HEADERS
from wolfsgi.core.middlewares.authorization import is_under
from wolfsgi.core.middlewares.cors import BaseCORS
from wolfsgi.asgi.session import HTTPSession


class CORS(BaseCORS):
    """The one of wolf. It should be the first middleware too."""

    def __call__(self, handler):
        async def cors_middleware(request, *args, **kwargs):
            if request.method == "OPTIONS":
                return self.preflight(request)
            # For the errors that the application turns into responses.
            request.environ[ERROR_HEADERS] = tuple(self.policy.headers())
            try:
                response = await handler(request, *args, **kwargs)
            except HTTPError as exc:
                # Another middleware may answer in its place.
                exc.headers = ResponseHeaders(exc.headers).copy()
                self.set_missing_headers(exc.headers)
                raise
            self.set_missing_headers(response.headers)
            return response

        return cors_middleware


async def refuse_anonymous(request, challenge: str) -> None:
    if await request.aget(User, default=None) is None:
        raise HTTPError(401, headers={"WWW-Authenticate": challenge})


@dataclass(kw_only=True)
class NoAnonymous:
    """Everything needs a user, except what is under the allowed URLs.

    There is no login page to lead to: a 401 tells how to authenticate.
    """
    allowed_urls: set[str] = field(default_factory=set)
    challenge: str = "Bearer"

    def __post_init__(self):
        self.unprotected = frozenset(map(PurePosixPath, self.allowed_urls))

    def __call__(self, handler):
        async def checker(request, *args, **kwargs):
            if not is_under(request.path, self.unprotected):
                await refuse_anonymous(request, self.challenge)
            return await handler(request, *args, **kwargs)

        return checker


@dataclass(kw_only=True)
class Protected:
    """Only what is under the protected URLs needs a user."""
    protected_urls: set[str] = field(default_factory=set)
    challenge: str = "Bearer"

    def __post_init__(self):
        self.protected = frozenset(map(PurePosixPath, self.protected_urls))

    def __call__(self, handler):
        async def checker(request, *args, **kwargs):
            if is_under(request.path, self.protected):
                await refuse_anonymous(request, self.challenge)
            return await handler(request, *args, **kwargs)

        return checker


__all__ = ["CORS", "HTTPSession", "NoAnonymous", "Protected"]
