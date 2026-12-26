import structlog
import itsdangerous
from dataclasses import dataclass, field
from http_session.cookie import SameSite, HashAlgorithm, SignedCookieManager
from http_session import Store, Session
from wolfsgi.core.abc.request import RequestProtocol


logger = structlog.get_logger("wolfsgi.core.middlewares.session")


# In seconds, for the cookies of a store whose sessions never expire.
DEFAULT_TTL = 3600


@dataclass(kw_only=True)
class BaseHTTPSession:
    """Give a HTTP session to each request, and keep it between them.

    A response saves the HTTP session, whatever its status. An error doesn't,
    a `HTTPError` included. The SQL session follows the same rule, but later:
    it is committed when the services are closed. See `wolfsgi.core.container`.

    The cookie lasts as long as the session in the store: without a `TTL`, it
    uses the one of the store. Both are extended by the requests that use the
    session, and only by them.

    The cookie is only sent to the host that gave it. A `domain` shares it
    with all its subdomains.
    """
    store: Store
    # They sign the cookies: they must not end up in a log.
    secret: str = field(repr=False)
    samesite: SameSite = SameSite.lax
    httponly: bool = True
    digest: str = HashAlgorithm.sha1.name
    TTL: int | None = None
    cookie_name: str = "sid"
    secure: bool = True
    save_new_empty: bool = False
    # Set it in production. Without one, it is random: the sessions are lost at
    # each restart, which is handy for tests, and the processes that are
    # started separately refuse the cookies of each other.
    salt: str | None = field(default=None, repr=False)
    domain: str | None = None

    def __post_init__(self):
        store_TTL = getattr(self.store, "TTL", None)
        if self.TTL is None:
            self.TTL = store_TTL or DEFAULT_TTL
        elif store_TTL and store_TTL != self.TTL:
            logger.warning(
                f"The session cookie lasts {self.TTL} seconds, but the store "
                f"keeps the sessions for {store_TTL} seconds.")
        if self.salt is None:
            logger.warning(
                "HTTPSession has no salt, a random one is used: the sessions "
                "will be lost at the next restart, and are not shared with "
                "the other processes. Set `salt` to keep them.")
        self.manager = SignedCookieManager(
            self.store,
            self.secret,
            salt=self.salt,
            digest=self.digest,
            TTL=self.TTL,
            cookie_name=self.cookie_name,
        )

    def get_known_id(self, request: RequestProtocol) -> str | None:
        """The session id of the cookie, if there is one and it is valid."""
        signed = request.cookies and request.cookies.get(self.cookie_name)
        if not signed:
            return None
        try:
            return str(self.manager.verify_id(signed), "utf-8")
        except itsdangerous.exc.BadSignature:
            # Expired, malformed, or signed with another secret.
            return None

    def set_cookie(self, request, response, session: Session) -> None:
        response.cookies[self.cookie_name] = self.manager.cookie(
            session.sid,
            request.root_path or "/",
            self.domain,
            secure=self.secure,
            samesite=self.samesite,
            httponly=self.httponly,
        )
