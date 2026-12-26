from kettu.exceptions import ParsingException
from wolfsgi.core.hosts import BaseTrustedHosts
from wolfsgi.asgi.request import Request
from wolfsgi.asgi.response import Response
from wolfsgi.asgi.types import Receive, Scope, Send
from wolfsgi.asgi.websocket import send_answer


class TrustedHosts(BaseTrustedHosts):
    """The one of wolf, around any ASGI application::

        app = TrustedHosts(app, hosts=("example.com", ".example.org"))

    The WebSockets are checked too. `ProxyMiddleware` has to be outside.
    """

    async def __call__(
            self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)

        request = Request(scope, receive)
        response = None
        try:
            if not self.is_trusted(request.domain):
                response = Response.error(400, "Host is not trusted.")
        except ParsingException as exc:
            response = Response.error(400, str(exc))
        if response is None:
            return await self.app(scope, receive, send)
        await send_answer(response, request, receive, send)
