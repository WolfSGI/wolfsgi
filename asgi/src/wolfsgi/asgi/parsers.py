from collections.abc import AsyncIterable, AsyncIterator
from io import BytesIO
from kettu.datastructures import Data
from kettu.exceptions import ContentTooLarge
from kettu.headers import ContentType
from kettu.parsers.multipart import Multipart
from wolfsgi.core.parsers import TOO_LARGE, BodyParser, multipart_parser


async def limited(
        body: AsyncIterable[bytes], max_size: int | None
) -> AsyncIterator[bytes]:
    size = 0
    async for chunk in body:
        size += len(chunk)
        if max_size is not None and size > max_size:
            raise ContentTooLarge(TOO_LARGE)
        yield chunk


async def parse_body(
        bodies: BodyParser,
        body: AsyncIterable[bytes],
        content_type: ContentType,
        length: int | None = None
) -> Data:
    """The data of a body, with the parsers and the limits of wolf.

    A form with files is parsed as it is received, by kettu, unless the
    application has its own parser for it. The others have to be complete
    anyway: they are given to the `BodyParser` of wolf.
    """
    if None not in (length, bodies.max_size) and length > bodies.max_size:
        raise ContentTooLarge(TOO_LARGE)

    chunks = limited(body, bodies.max_size)
    if bodies.get(content_type.mimetype) is not multipart_parser:
        content = b"".join([chunk async for chunk in chunks])
        return bodies.parse_limited(BytesIO(content), content_type)

    form = Multipart(content_type.as_header(), charsets=bodies.charsets)
    async for chunk in chunks:
        form.feed_data(chunk)
    form.close()
    return Data(form=form.form)
