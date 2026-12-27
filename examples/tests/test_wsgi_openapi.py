"""The same API as in `test_openapi`, on a WSGI server."""
import pytest
from httpx import Client, WSGITransport
from openapi_spec_validator import validate


@pytest.fixture
def client(examples):
    app = examples("wsgi_openapi", "wsgi/openapi")
    with Client(
            transport=WSGITransport(app), base_url="http://test") as client:
        yield client


@pytest.fixture
def ana(client):
    token = client.post("/token").json()["token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def test_sql(ana):
    created = ana.post(
        "/heroes", json={"name": "Zorro", "born": "1919-08-09"})
    assert created.status_code == 201
    # Neither the notes, that are stored, nor a date in another format.
    zorro = {"name": "Zorro", "born": "1919-08-09", "id": 1}
    assert created.json() == zorro
    assert ana.get("/heroes/1").json() == zorro
    assert ana.get("/heroes/2").status_code == 404
    assert ana.post(
        "/heroes", json={"name": "Zorro"}).status_code == 409

    ana.post("/heroes", json={"name": "Ana"})
    names = [hero["name"] for hero in ana.get("/heroes").json()]
    assert names == ["Ana", "Zorro"]
    assert ana.get("/heroes?limit=1&offset=1").json() == [zorro]
    assert ana.get("/heroes?name=Zorro&name=X").json() == [zorro]
    assert ana.get("/heroes.csv").text == (
        "id,name,born\r\n1,Zorro,1919-08-09\r\n2,Ana,\r\n")
    for status, name in ((201, "Bob"), (200, "Eve")):
        put = ana.put("/heroes/3", json={"name": name})
        assert (put.status_code, put.json()) == (
            status, {"name": name, "born": None, "id": 3})
        assert ana.get("/heroes/3").json() == put.json()
    assert ana.delete("/heroes/1").status_code == 204
    assert ana.delete("/heroes/1").status_code == 404


def test_all_the_errors_at_once(ana):
    refused = ana.post("/heroes", json={"name": "", "born": "x"})
    assert refused.status_code == 422
    assert refused.headers["content-type"] == "application/problem+json"
    assert [(error["in"], error["pointer"])
            for error in refused.json()["errors"]] == [
        ("body", "#/name"), ("body", "#/born")]

    refused = ana.get("/heroes?limit=1000&offset=x")
    assert [(error["in"], error["name"])
            for error in refused.json()["errors"]] == [
        ("query", "limit"), ("query", "offset")]
    # Without a body. Malformed, it is still a 400 of wolf.
    assert ana.post("/heroes").status_code == 422
    assert ana.post(
        "/heroes", content=b"{",
        headers={"Content-Type": "application/json"}).status_code == 400


def test_document(client):
    assert client.get("/heroes").status_code == 401
    document = client.get("/openapi.json").json()
    validate(document)
    assert document["paths"].keys() == {
        "/token", "/heroes", "/heroes.csv", "/heroes/{hero_id}"}
    assert document["paths"]["/heroes.csv"]["get"]["responses"]["200"][
        "content"] == {"text/csv;charset=utf-8": {}}
    # Told by the middleware.
    assert "security" not in document["paths"]["/token"]["post"]
    add = document["paths"]["/heroes"]["post"]
    assert add["responses"].keys() == {"201", "400", "401", "409", "422"}
    assert add["security"] == [{"jwt": []}]
    assert [
        (parameter["name"], parameter["required"])
        for parameter in document["paths"]["/heroes"]["get"]["parameters"]
    ] == [("limit", False), ("offset", False), ("name", False)]
    assert client.get("/docs").status_code == 200
