import json
import pytest
from svcs import Container
from webtest import Upload


EXAMPLE = ("upload", "wsgi/fileupload")


def upload(client, content=b"Some text.", name="notes.txt", metadata="{}"):
    """Send a file as FilePond does: its metadata, then its content."""
    response = client.put("/", [
        ("filename", metadata),
        ("filename", Upload(name, content, "text/plain")),
    ], content_type="multipart/form-data")
    assert response.content_type == "text/plain"
    return response.text


def existing_files(client):
    page = client.get("/").html
    return json.loads(page.find("script", role="existingFiles").string)


def test_index(client):
    page = client.get("/").html
    assert page.form["data-upload"] == "true"
    assert existing_files(client) == {}

    # FilePond comes before the script that uses it.
    scripts = [script["src"] for script in page.select("script[src]")]
    assert [script.rsplit("/", 1)[1] for script in scripts] == [
        "filepond.js", "upload.js"]
    client.get(scripts[1], status=200)


def test_upload(client):
    from wsgi.fileupload.storage import Storage

    content = b"0123456789" * 1000  # More than one block.
    ticket = upload(client, content)
    assert existing_files(client) == {"filename": [{
        "id": ticket,
        "name": "notes.txt",
        "size": len(content),
        "type": "text/plain",
    }]}
    with Container(client.app.services) as services:
        storage = services.get(Storage)
        assert b"".join(storage.stream(ticket)) == content


def test_several_uploads(client):
    tickets = {upload(client, name="a.txt"), upload(client, name="b.txt")}
    files = existing_files(client)["filename"]
    assert {file["id"] for file in files} == tickets
    assert {file["name"] for file in files} == {"a.txt", "b.txt"}


def test_file_name_is_not_html(client):
    name = "</script><b>.txt"
    upload(client, name=name)
    assert "</script><b>" not in client.get("/").text
    (file,) = existing_files(client)["filename"]
    assert file["name"] == name


def test_delete(client):
    kept, deleted = upload(client), upload(client)
    client.delete(f"/?ticket={deleted}", status=200)
    file, = existing_files(client)["filename"]
    assert file["id"] == kept


@pytest.mark.parametrize("ticket", (
    "12345678-1234-4678-9234-567812345678", "../store.db", ""))
def test_unknown_file(client, ticket):
    client.delete("/", params={"ticket": ticket}, status=404)
    client.get(f"/files/{ticket}", status=404)


def test_metadata_named_as_ours(client):
    """A visitor can send any JSON."""
    ticket = upload(client, metadata='{"size": 1, "ticket": 2, "data": 3}')
    (file,) = existing_files(client)["filename"]
    assert (file["id"], file["size"]) == (ticket, 10)


def test_store_without_ticket(client):
    from wsgi.fileupload.storage import Storage

    with Container(client.app.services) as services:
        storage = services.get(Storage)
        info = storage.store([b"data"], metadata={"filename": "a"})
        assert storage.info(info.ticket) == info
        assert list(storage.infos) == [info.ticket]


def test_download(client):
    content = b"0123456789" * 10_000
    ticket = upload(client, content, "déjà vu.txt")
    link = client.get("/").html.find("a")
    assert link.text == "déjà vu.txt"
    answer = client.get(link["href"])
    assert answer.body == content
    assert answer.headers["Content-Length"] == "100000"
    assert answer.headers["Content-Disposition"].startswith("attachment")
    etag = answer.headers["ETag"]

    # The browser has it, or only its start.
    client.get(link["href"], headers={"If-None-Match": etag}, status=304)
    client.get(link["href"], headers={"If-Match": '"other"'}, status=412)
    answer = client.get(link["href"], headers={
        "Range": "bytes=99995-", "If-Range": etag}, status=206)
    assert answer.body == b"56789"
    assert answer.headers["Content-Range"] == "bytes 99995-99999/100000"
    answer = client.get(link["href"], headers={
        "Range": "bytes=99995-", "If-Range": '"other"'}, status=200)
    assert answer.body == content
    client.get(link["href"], headers={"Range": "bytes=100000-"}, status=416)


def test_submit(client):
    client.get("/").form.submit(status=303)


def test_failed_upload_is_not_stored(client, monkeypatch):
    from wsgi.fileupload.storage import Uploader

    def upload_and_fail(self, binary, metadata):
        original(self, binary, metadata)
        raise RuntimeError("A mistake.")

    original = Uploader.upload
    monkeypatch.setattr(Uploader, "upload", upload_and_fail)
    client.put("/", [
        ("filename", "{}"),
        ("filename", Upload("notes.txt", b"Some text.", "text/plain")),
    ], content_type="multipart/form-data", status=500)
    assert existing_files(client) == {}


def test_failed_storage_is_an_error(client, monkeypatch):
    from wsgi.fileupload.storage import Storage

    def fail(self, *args, **kwargs):
        raise OSError("No space left.")

    monkeypatch.setattr(Storage, "store", fail)
    client.put("/", [
        ("filename", "{}"),
        ("filename", Upload("notes.txt", b"Some text.", "text/plain")),
    ], content_type="multipart/form-data", status=500)
    assert existing_files(client) == {}
