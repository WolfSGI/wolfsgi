from functools import cached_property
from pathlib import PurePosixPath


class immutable_cached_property(cached_property):

    def __set__(self, instance, value):
        raise AttributeError("can't set attribute")

    def __delete__(self, instance):
        del instance.__dict__[self.attrname]


def normalize(path: str | PurePosixPath) -> str:
    """Same as `str(PurePosixPath(path))`, without creating the path.

    Python 3.12 never frees the parts of the paths it has seen: with the URLs
    of the requests, the memory would grow forever.
    """
    if not isinstance(path, str):
        return str(path)
    root = path[:len(path) - len(path.lstrip("/"))]
    if len(root) > 2:
        root = "/"
    parts = [part for part in path.split("/") if part and part != "."]
    return (root + "/".join(parts)) or "."
