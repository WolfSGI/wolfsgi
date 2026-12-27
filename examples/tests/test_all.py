"""The `all` command serves the examples together, each under its own path."""
import pytest
from webtest import TestApp


PACKAGES = (
    "wsgi/routing", "wsgi/fileupload", "wsgi/gql", "wsgi/traject",
    "wsgi/zodb", "wsgi/jobs")


def test_all(examples, monkeypatch):
    monkeypatch.setenv("RQ_REDIS_URL", "redis://localhost:1")
    client = TestApp(examples("all", *PACKAGES))
    client.get("/", status=404)

    for path in ("/upload", "/graphql/authors", "/traject", "/jobs"):
        client.get(path, headers={"Accept": "text/html"}, status=200)

    for path in ("/routing", "/zodb"):
        response = client.get(path, status=303)
        assert response.location == f"{path}/login"
        response.follow(status=200)
