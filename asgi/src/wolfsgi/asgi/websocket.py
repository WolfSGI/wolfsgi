"""A WebSocket starts with a request like the others: a GET.

Its view is thus an ordinary one. The middlewares run, the HTTP session and the
user are there, and a `HTTPError` refuses the connection. To accept it, the
view returns who will talk::

    @router.register("/chat")
    async def chat(request):
        user = await request.aget(User)

        async def talk(socket):
            async for message in socket:
                await socket.send(f"{user.id}: {message}")

        return WebSocketResponse(talk)

`talk` is to a WebSocket what a generator is to a streamed response: it starts
once the services of the view are closed. A connection can last for hours, a
SQL session should not. It binds the request again when it needs services, for
a message for instance::

    async with request.bind(services):
        ...
"""
from collections.abc import AsyncIterator, Awaitable, Callable, Collection
from wolfsgi.asgi.request import ClientDisconnected, Request
from wolfsgi.asgi.response import Response
from wolfsgi.asgi.sending import (
    close_response, encode_headers, send_response)
from wolfsgi.asgi.types import Message, Receive, Send


class WebSocket:

    def __init__(self, receive: Receive, send: Send):
        self._receive = receive
        self._send = send

    async def receive(self) -> str | bytes:
        message = await self._receive()
        if message["type"] == "websocket.disconnect":
            raise ClientDisconnected()
        text = message.get("text")
        return message["bytes"] if text is None else text

    async def __aiter__(self) -> AsyncIterator[str | bytes]:
        """The messages, until the client leaves."""
        try:
            while True:
                yield await self.receive()
        except ClientDisconnected:
            return

    async def send(self, message: str | bytes) -> None:
        key = "text" if isinstance(message, str) else "bytes"
        await self._send({"type": "websocket.send", key: message})


class WebSocketResponse(Response):
    """Accept a WebSocket, unless it comes from the page of another site.

    CORS doesn't protect it: any page can open one, and the browser may send
    the cookies. The `origins` are the other sites that can use it, such as
    "https://app.example.com", or "*" for all of them. The clients that are
    not browsers have no origin, and are accepted.
    """

    def __init__(
            self,
            talk: Callable[[WebSocket], Awaitable[None]],
            *,
            origins: Collection[str] = (),
            subprotocol: str | None = None,
            headers=None
    ):
        super().__init__(101, headers=headers)
        self.talk = talk
        self.origins = origins
        self.subprotocol = subprotocol

    def accepts(self, request: Request) -> bool:
        origin = request.headers.origin
        if origin is None or "*" in self.origins or origin in self.origins:
            return True
        # Not the scheme: a proxy can receive "https" and send "http".
        host = request.headers.get("Host", "")
        return origin.lower().partition("://")[2] == host.lower()


def close_message(code: int) -> Message:
    """The norm has a default code and reason, but some clients need them."""
    return {"type": "websocket.close", "code": code, "reason": ""}


async def answer_websocket(
        response: Response, request: Request, receive: Receive, send: Send
) -> None:
    await receive()  # websocket.connect

    if isinstance(response, WebSocketResponse):
        await send({
            "type": "websocket.accept",
            "subprotocol": response.subprotocol,
            "headers": encode_headers(response.headers.items())})
        code = 1011  # An internal error.
        try:
            await response.talk(WebSocket(receive, send))
            code = 1000
        except ClientDisconnected:
            code = None
        finally:
            try:
                if code is not None:
                    await send(close_message(code))
            finally:
                await close_response(response)
        return

    if "websocket.http.response" not in (
            request.environ.get("extensions") or ()):
        # The server answers with a 403. The code is that of a refusal.
        await send(close_message(1008))
        return

    async def refuse(message):
        await send({**message, "type": f"websocket.{message['type']}"})

    await send_response(response, request, receive, refuse)


async def send_answer(
        response: Response, request: Request, receive: Receive, send: Send
) -> None:
    """Send a response to what was asked: a HTTP request or a WebSocket."""
    if request.environ["type"] == "websocket":
        if (isinstance(response, WebSocketResponse)
                and not response.accepts(request)):
            response = request.response_cls.error(
                403, "Origin is not accepted.")
        await answer_websocket(response, request, receive, send)
        return
    if isinstance(response, WebSocketResponse):
        response = request.response_cls.error(
            426, headers={"Upgrade": "websocket"})
    await send_response(response, request, receive, send)
