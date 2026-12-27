import shutil
import sys
import pytest
from importlib import import_module
from pathlib import Path
from webtest import TestApp


EXAMPLES = Path(__file__).parent.parent.resolve()

# What the examples write when they run.
DATA = shutil.ignore_patterns(
    "__pycache__", "*~", "#*#", "*.mo",
    "database.db", "example.fs*", "sessions", "test.mail", "uploads"
)


@pytest.fixture
def examples(tmp_path, monkeypatch):
    """Give a function that starts an example, as `example.py` does.

    An example writes next to its code. It is executed from a copy, without
    any data: the tests can't alter yours, nor depend on them.
    """
    root = tmp_path / "examples"
    root.mkdir()
    shutil.copy(EXAMPLES / "example.py", root)
    shutil.copy(EXAMPLES / "permissions.py", root)
    monkeypatch.syspath_prepend(root)
    # Not in the way of the copies: `python -m pytest` adds this one.
    known = set(sys.modules)

    def start(command: str, *packages: str):
        """Give the application that the command serves.

        The packages are the folders that it needs, like `wsgi/routing`.
        """
        for package in packages:
            shutil.copytree(EXAMPLES / package, root / package, ignore=DATA)
            group = Path(package).parent
            shutil.copy(EXAMPLES / group / "__init__.py", root / group)

        served = []
        example = import_module("example")
        # granian calls the function too, in the process that it starts.
        monkeypatch.setattr(
            example, "serve",
            lambda create, host, port, interface="wsgi": served.append(create()))
        getattr(example, command)()
        app, = served
        return app

    yield start

    for name in set(sys.modules) - known:
        origin = getattr(sys.modules[name], "__file__", None)
        paths = [origin] if origin else getattr(
            sys.modules[name], "__path__", ())
        if any(Path(path).is_relative_to(root) for path in paths):
            del sys.modules[name]


@pytest.fixture
def client(examples, request):
    """A browser on the example that the module tests: see `EXAMPLE`."""
    return TestApp(examples(*request.module.EXAMPLE))
