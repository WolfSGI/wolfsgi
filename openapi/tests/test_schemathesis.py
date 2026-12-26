"""The same views against their own description, with generated requests."""
import pytest
import schemathesis
from hypothesis import settings
from test_both import KINDS, add_views


def load(kind):
    create, tools, _, _ = KINDS[kind]
    loader = getattr(schemathesis.openapi, f"from_{kind}")
    return loader("/openapi.json", add_views(create(), tools))


@pytest.fixture
def asgi_application():
    """Another one for each test: schemathesis stops it at the end."""
    return load("asgi")


wsgi_schema = load("wsgi").exclude(path="/wrong")
asgi_schema = schemathesis.pytest.from_fixture(
    "asgi_application").exclude(path="/wrong")

# pydantic converts what it can, "3" or `false` to an integer for instance: the
# schema is stricter than the application.
LAX = [schemathesis.checks.CHECKS.get_one("negative_data_rejection")]


@wsgi_schema.parametrize()
@settings(max_examples=50, deadline=None)
def test_wsgi(case):
    case.call_and_validate(excluded_checks=LAX)


@asgi_schema.parametrize()
@settings(max_examples=50, deadline=None)
def test_asgi(case):
    case.call_and_validate(excluded_checks=LAX)
