"""Folders and documents found by async factories, on an ASGI server."""
import pytest
from httpx import ASGITransport, AsyncClient
from wolfsgi.asgi.lifespan import running


pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(examples):
    app = examples("asgi_traject", "asgi/traject")
    async with running(app), AsyncClient(
            transport=ASGITransport(app), base_url="http://test") as client:
        yield client


async def add_folder(client, name):
    response = await client.post("/folders", json={"name": name})
    assert response.status_code == 201
    return response.headers["Location"]


async def add_document(client, folder, title):
    response = await client.post(
        f"{folder}/documents", json={"title": title, "text": "Some text"})
    assert response.status_code == 201
    return response.headers["Location"]


async def test_folders(client):
    assert (await client.get("/folders")).json() == []
    films = await add_folder(client, "Films")
    books = await add_folder(client, "Books")
    assert (await client.get("/folders")).json() == [
        {"name": "Books", "url": books}, {"name": "Films", "url": films}]
    assert (await client.get(films)).json() == {
        "name": "Films", "documents": []}


async def test_documents(client):
    folder = await add_folder(client, "Films")
    document = await add_document(client, folder, "Zorro")
    assert document.startswith(f"{folder}/documents/")
    assert (await client.get(folder)).json() == {
        "name": "Films", "documents": [{"title": "Zorro", "url": document}]}
    assert (await client.get(document)).json() == {
        "title": "Zorro", "text": "Some text"}

    changed = {"title": "Zorro 2", "text": "Another text"}
    assert (await client.put(document, json=changed)).status_code == 204
    assert (await client.get(document)).json() == changed

    assert (await client.delete(document)).status_code == 204
    assert (await client.get(document)).status_code == 404
    assert (await client.get(folder)).json()["documents"] == []


async def test_document_of_another_folder(client):
    films = await add_folder(client, "Films")
    books = await add_folder(client, "Books")
    document = await add_document(client, films, "Zorro")
    elsewhere = document.replace(films, books)
    assert (await client.get(elsewhere)).status_code == 404


@pytest.mark.parametrize("path", (
    "/", "/unknown", "/folders/unknown", "/folders/unknown/documents/unknown"))
async def test_not_found(client, path):
    assert (await client.get(path)).status_code == 404


@pytest.mark.parametrize("body", ({}, {"name": 3}, ["name"], "name"))
async def test_wrong_body(client, body):
    assert (await client.post("/folders", json=body)).status_code == 400
    assert (await client.get("/folders")).json() == []


async def test_method_not_allowed(client):
    folder = await add_folder(client, "Films")
    assert (await client.delete(folder)).status_code == 405
