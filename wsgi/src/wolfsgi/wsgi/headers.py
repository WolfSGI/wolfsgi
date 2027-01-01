from functools import lru_cache
from typing import Any
from kettu.request import RequestHeaders
from wolfsgi.wsgi.types import WSGIEnviron


@lru_cache(maxsize=256)
def environ_key(name: str) -> str:
    """The key of a header in the environ. The names come from the code."""
    key = name.upper().replace("-", "_")
    return key if key in ("CONTENT_TYPE", "CONTENT_LENGTH") else f"HTTP_{key}"


class Headers(RequestHeaders):
    """The headers of a WSGI request, each one parsed when it is first read."""

    __slots__ = ("environ",)

    def __init__(self, environ: WSGIEnviron):
        super().__init__()
        self.environ = environ

    def get_raw(self, name: str) -> str | None:
        return self.environ.get(environ_key(name))

    def get(self, name: str, default: Any = None) -> str | Any:
        """Any header, as it was received. An empty one is a missing one."""
        return self.get_raw(name) or default
