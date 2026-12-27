"""Send the responses of wolf, as they are, to an ASGI server.

A view returns the same `Response` as with WSGI. Its body can also be an async
generator: this is how the server-sent events of `wolfsgi.asgi.events` are made.
"""
import asyncio
from collections.abc import AsyncIterator, Iterator
from functools import partial
from pathlib import Path
from kettu.constants import EMPTY_STATUSES
from wolfsgi.core.response import (
    BaseFileResponse, BaseResponse, read_part)
from wolfsgi.asgi.events import EventStream
from wolfsgi.asgi.request import Request
from wolfsgi.asgi.threads import in_thread, is_async
from wolfsgi.asgi.types import Receive, Send


BLOCK_SIZE = 64 * 1024


def encode_headers(headers) -> list[tuple[bytes, bytes]]:
    return [(name.encode("latin-1"), value.encode("latin-1"))
            for name, value in headers]


async def read_iterator(blocks: Iterator[bytes]) -> AsyncIterator[bytes]:
    while (block := await in_thread(next, blocks, None)) is not None:
        yield block


async def read_file(response: BaseFileResponse) -> AsyncIterator[bytes]:
    """The file, or the part of it that was asked for."""
    file = response.body
    if isinstance(file, Path):
        file = await in_thread(file.open, "rb")
    try:
        if response.part is None:
            blocks = iter(partial(file.read, BLOCK_SIZE), b"")
        else:
            blocks = read_part(file, *response.part, BLOCK_SIZE)
        while (block := await in_thread(next, blocks, None)) is not None:
            yield block
    finally:
        file.close()


def prepare_file(
        response: BaseFileResponse, request: Request) -> int | None:
    """Select the part that is asked for. Return a length that is not told.

    To call in a thread: the disk is asked for the size.
    """
    response.select_part(request.headers, request.method)
    if (response.status in EMPTY_STATUSES
            or "Content-Length" in response.headers):
        return None
    return response.get_size()


async def left(receive: Receive) -> None:
    """Return when the client leaves."""
    while (await receive())["type"] != "http.disconnect":
        pass


async def send_blocks(
        blocks: AsyncIterator[bytes], receive: Receive, send: Send,
        keep_alive: float | None = None) -> None:
    """Send a stream, and stop it when the client leaves.

    The generator is cancelled where it waits: its `finally` and its services
    are closed at once, not at the next event.
    """
    sending = asyncio.Lock()

    async def send_block(block):
        async with sending:
            await send({
                "type": "http.response.body",
                "body": block, "more_body": True})

    async def write():
        try:
            async for block in blocks:
                await send_block(block)
        finally:
            await blocks.aclose()

    async def ping():
        """Beside the generator, that can wait as long as it wants."""
        while True:
            await asyncio.sleep(keep_alive)
            await send_block(b":\n\n")

    writing = asyncio.create_task(write())
    tasks = [writing, asyncio.create_task(left(receive))]
    if keep_alive is not None:
        tasks.append(asyncio.create_task(ping()))
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()  # Does nothing if everything was sent.
        await asyncio.wait(tasks)
    if not writing.cancelled():
        writing.result()  # Its error, if any.


async def close_response(response: BaseResponse) -> None:
    """The same as `Response.close`, for finishers that are async or not.

    Those that are not can block: they run in a thread.
    """
    if hasattr(response.body, "close"):
        await in_thread(response.body.close)
    while response._finishers:
        finisher = response._finishers.popleft()
        if is_async(finisher):
            await finisher(response)
        else:
            await in_thread(finisher, response)


async def send_response(
        response: BaseResponse, request: Request, receive: Receive, send: Send
) -> None:
    method = request.method
    is_empty = response.status in EMPTY_STATUSES
    content, size = b"", None

    if isinstance(response, BaseFileResponse):
        size = await in_thread(prepare_file, response, request)
        blocks = read_file(response)
    elif isinstance(response.body, AsyncIterator):
        blocks = response.body
    elif (content := response.get_content()) is None:
        blocks = read_iterator(response.body)
    else:
        blocks = None
        # A view for HEAD may not know the body that GET would have.
        if method != "HEAD" or response.body is not None:
            size = len(content)

    headers = list(response.headers.items())
    if (size is not None and not is_empty
            and "Content-Length" not in response.headers):
        headers.append(("content-length", str(size)))

    try:
        await send({
            "type": "http.response.start",
            "status": response.status.value,
            "headers": encode_headers(headers)})
        if method == "HEAD" or is_empty:
            content = b""
        elif blocks is not None:
            await send_blocks(
                blocks, receive, send,
                response.keep_alive if isinstance(response, EventStream)
                else None)
            content = b""
        await send({"type": "http.response.body", "body": content})
    finally:
        await close_response(response)  # After the last byte.
