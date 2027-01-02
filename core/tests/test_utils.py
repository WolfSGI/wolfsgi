import pytest
from wolfsgi.core.utils import immutable_cached_property


class Page:

    def __init__(self, path):
        self.environ = {"path": path}

    @immutable_cached_property
    def path(self):
        return self.environ["path"]


def test_immutable_cached_property():
    page = Page("/a")
    # Not read yet.
    del page.path
    assert page.path == "/a"
    with pytest.raises(AttributeError):
        page.path = "/b"

    page.environ["path"] = "/b"
    assert page.path == "/a"
    del page.path
    assert page.path == "/b"
