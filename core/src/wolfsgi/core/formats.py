"""How some data is written, in a response or anywhere else.

This is a module and not an `Enum`: an application or a package adds its own
formats, by inheriting from `Format`.
"""
import csv
import orjson
from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from io import StringIO
from typing import Any
from kettu.headers import ContentType
from wolfsgi.core import response
from wolfsgi.core.request import BaseRequest


class Format(ABC):
    """`@responds` makes one for a view, with the options that it was given.

    It is shared by the requests: it must not keep anything about them.

    It can also be used alone, without any request::

        CSV(columns=("name", "age")).serialize(heroes)
    """
    # Already parsed: with a string, it would be for each response.
    content_type: ContentType

    @abstractmethod
    def serialize(self, data: Any) -> response.BodyT:
        """The data, in this format."""

    def render(self, request: BaseRequest, data: Any) -> response.BodyT:
        """The body of a response, that can depend on the request."""
        return self.serialize(data)


class JSON(Format):
    """A dict or a list."""

    content_type = response.JSON

    def serialize(self, data):
        if not isinstance(data, (dict, list)):
            raise TypeError(f"Unable to render type: {type(data)}.")
        return orjson.dumps(data)


class CSV(Format):
    """Some rows: lists of values, or dicts if there are `columns`.

    The columns are the first line, and the keys to read in the dicts. Their
    other keys are not sent.
    """
    content_type = ContentType("text/csv", {"charset": "utf-8"})

    def __init__(
            self, *, columns: Sequence[str] | None = None,
            delimiter: str = ","):
        self.columns = columns
        self.delimiter = delimiter

    def serialize(self, data: Iterable):
        output = StringIO(newline="")
        if self.columns is None:
            csv.writer(output, delimiter=self.delimiter).writerows(data)
        else:
            writer = csv.DictWriter(
                output, self.columns, delimiter=self.delimiter,
                extrasaction="ignore")
            writer.writeheader()
            writer.writerows(data)
        return output.getvalue()


class Raw(Format):
    """A body that is already written: some text, some bytes, or a stream."""

    def __init__(self, *, content_type: str):
        self.content_type = ContentType.from_string(content_type)

    def serialize(self, data):
        return data
