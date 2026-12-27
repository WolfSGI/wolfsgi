"""Server-sent events: a response that never ends, read by `EventSource`.

https://html.spec.whatwg.org/multipage/server-sent-events.html
"""
import re
import orjson
from collections.abc import AsyncIterator, Iterator
from wolfsgi.asgi.response import Response
from wolfsgi.core.response import HeadersT


# Not `splitlines`: it also cuts at characters that are not line ends here.
LINE_END = re.compile(rb"\r\n|\r|\n")


def sse(
        data: str | bytes | dict | list,
        *,
        event: str | None = None,
        id: str | int | None = None,
        retry: int | None = None
) -> bytes:
    """Write an event. A dict or a list is sent in JSON.

    The browser sends the last `id` back when it reconnects, in the
    `Last-Event-ID` header. It waits for `retry` milliseconds before.
    """
    if isinstance(data, (dict, list)):
        data = orjson.dumps(data)
    elif isinstance(data, str):
        data = data.encode()
    lines = [b"data: " + line for line in LINE_END.split(data)]
    for name, value in (("event", event), ("id", id), ("retry", retry)):
        if value is not None:
            line = f"{name}: {value}".encode()
            if LINE_END.search(line):
                # It would write other fields, or another event.
                raise ValueError(f"{name!r} must be on a single line.")
            lines.append(line)
    return b"\n".join(lines) + b"\n\n"


class EventStream(Response):
    """Send the events of a generator, as they come::

        async def ticks():
            while True:
                yield sse(time.strftime("%H:%M:%S"))
                await asyncio.sleep(1)

        return EventStream(ticks())

    A comment is sent every `keep_alive` seconds, that the browser ignores: a
    proxy closes a connection that stays silent.
    """

    def __init__(
            self,
            events: AsyncIterator[bytes] | Iterator[bytes],
            headers: HeadersT | None = None,
            *,
            keep_alive: float = 15
    ):
        super().__init__(200, events, headers)
        self.keep_alive = keep_alive
        self.headers["Content-Type"] = "text/event-stream"
        self.headers.setdefault("Cache-Control", "no-store")
        # nginx would wait for a full buffer before it sends anything.
        self.headers.setdefault("X-Accel-Buffering", "no")
