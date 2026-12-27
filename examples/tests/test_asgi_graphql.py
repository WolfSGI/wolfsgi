"""The same GraphQL as in `test_gql`, with async resolvers."""
import asyncio
import pytest
from httpx import ASGITransport, AsyncClient
from wolfsgi.asgi.lifespan import running
from wolfsgi.sql.asyncio import AsyncSession


pytestmark = pytest.mark.anyio

ADD_AUTHOR = """mutation ($email: String!, $name: String) {
  addAuthor(email: $email, name: $name, age: 45) { id }
}"""

ADD_DOCUMENT = """mutation ($author: Int!, $title: String!) {
  addDocument(
    authorId: $author, title: $title, category: "boring", text: "blah."
  ) { id author { name } }
}"""

DOCUMENTS = """query ($category: String) {
  documents(category: $category) { title author { name } }
}"""


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(examples):
    app = examples("asgi_graphql", "asgi/gql")
    async with running(app), AsyncClient(
            transport=ASGITransport(app), base_url="http://test") as client:
        yield client


async def execute(client, path, query, **variables):
    response = await client.post(
        path, json={"query": query, "variables": variables})
    assert response.status_code == 200
    return response.json()


@pytest.fixture
async def content(client):
    """Two authors, with two documents each."""
    for id, name in enumerate(("Ana", "Bob"), 1):
        assert await execute(
            client, "/authors", ADD_AUTHOR,
            email=f"{name}@test.com", name=name
        ) == {"data": {"addAuthor": {"id": id}}}
        for number in (1, 2):
            added = await execute(
                client, "/documents", ADD_DOCUMENT,
                author=id, title=f"{name} {number}")
            assert added["data"]["addDocument"]["author"] == {"name": name}


@pytest.mark.parametrize("path", ("/authors", "/documents"))
async def test_graphiql(client, path):
    response = await client.get(path, headers={"Accept": "text/html"})
    assert response.headers["content-type"].startswith("text/html")
    assert "GraphiQL" in response.text


AUTHORS = [
    {"name": name, "documents": [
        {"title": f"{name} {number}"} for number in (1, 2)]}
    for name in ("Ana", "Bob")
]


async def test_authors(client, content):
    query = "{ authors { name documents { title } } }"
    assert await execute(client, "/authors", query) == {
        "data": {"authors": AUTHORS}}


@pytest.fixture
def turns(monkeypatch):
    """Refuse two SQL queries at the same time.

    An `AsyncSession` only does when it has to open a connection.
    """
    current = []

    def one_at_a_time(name):
        method = getattr(AsyncSession, name)

        async def call(*args, **kwargs):
            assert not current, "Another query is running."
            current.append(name)
            try:
                await asyncio.sleep(0)
                return await method(*args, **kwargs)
            finally:
                current.remove(name)
        monkeypatch.setattr(AsyncSession, name, call)

    for name in ("exec", "get"):
        one_at_a_time(name)


async def test_fields_that_read_at_the_same_time(client, content, turns):
    """strawberry runs them together, on a single SQL session."""
    query = """{
      first: authors { name documents { title } }
      second: authors { name documents { title } }
      third: authors { documents { author { documents { title } } } }
    }"""
    result = await execute(client, "/authors", query)
    assert "errors" not in result
    assert result["data"]["first"] == result["data"]["second"] == AUTHORS
    assert result["data"]["third"] == [
        {"documents": 2 * [{"author": {"documents": author["documents"]}}]}
        for author in AUTHORS]


@pytest.mark.parametrize("category, count", (
    (None, 4), ("", 4), ("boring", 4), ("funny", 0)
))
async def test_documents(client, content, category, count):
    result = await execute(client, "/documents", DOCUMENTS, category=category)
    documents = [
        {"title": document["title"], "author": {"name": author["name"]}}
        for author in AUTHORS for document in author["documents"]]
    assert result == {"data": {"documents": documents[:count]}}


async def test_several_mutations(client):
    """These are executed one after the other, as GraphQL wants."""
    result = await execute(client, "/authors", """mutation {
      ana: addAuthor(email: "ana@test.com", name: "Ana", age: 20) { id }
      bob: addAuthor(email: "bob@test.com", name: "Bob", age: 30) { id }
    }""")
    assert result == {"data": {"ana": {"id": 1}, "bob": {"id": 2}}}


async def test_query_with_get(client, content):
    response = await client.get(
        "/authors", params={"query": "{ authors { name } }"})
    assert response.json() == {
        "data": {"authors": [{"name": "Ana"}, {"name": "Bob"}]}}


async def test_mutation_with_get(client):
    # Following a link must not change anything.
    refused = await client.get("/authors", params={
        "query": 'mutation { addAuthor(email: "a", name: "A", age: 1) { id } }'
    })
    assert refused.status_code == 400
    assert await execute(client, "/authors", "{ authors { name } }") == {
        "data": {"authors": []}}


async def test_email_already_used(client, content):
    result = await execute(
        client, "/authors", ADD_AUTHOR, email="Ana@test.com", name="Other")
    assert result["data"] is None
    error, = result["errors"]
    assert error["message"] == "This email is already used."
    assert error["path"] == ["addAuthor"]


async def test_refused_mutation_beside_others(client):
    """The others are kept: each one has its own savepoint."""
    result = await execute(client, "/authors", """mutation {
      ana: addAuthor(email: "ana@test.com", name: "Ana", age: 20) { id }
      again: addAuthor(email: "ana@test.com", name: "Again", age: 20) { id }
    }""")
    assert len(result["errors"]) == 1
    assert await execute(client, "/authors", "{ authors { name } }") == {
        "data": {"authors": [{"name": "Ana"}]}}


async def test_query_error(client):
    result = await execute(client, "/authors", "{ authors { unknown } }")
    assert "unknown" in result["errors"][0]["message"]


async def test_malformed_request(client):
    response = await client.post(
        "/authors", content=b"{", headers={"Content-Type": "application/json"})
    assert response.status_code == 400
