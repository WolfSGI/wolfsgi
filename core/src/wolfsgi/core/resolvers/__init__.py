from typing import Protocol, Any
from urllib.parse import quote
from trailway import Located
from wolfsgi.core.abc.request import RequestProtocol
from wolfsgi.core.abc.response import ResponseProtocol


class APIView:
    """Marker class that has methods named after HTTP METHODS.
    """
    pass


def located_path(context: Any) -> str:
    """The path of a context, as it is written in a URL.

    What is not located is the root: its path is empty.
    """
    if type(context) is not Located:
        return ""
    # It was decoded, like the path of the request it comes from.
    return quote(context.__path__)


class Extra(dict):
    pass


class Params(dict):
    pass


class URIResolver(Protocol):

    def resolve(self, request: RequestProtocol) -> ResponseProtocol:
        raise NotImplementedError("this method needs to be overridden.")
