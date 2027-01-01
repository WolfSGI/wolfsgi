# Response

A view answers with a `Response`, or refuses by raising a `HTTPError`.

```python
from kettu.exceptions import HTTPError
from webtest import TestApp
from wolfsgi.wsgi import Application, Response


app = Application()
client = TestApp(app)
route = app.resolver.router.register

books = {"1": "Dune"}


@route("/books/{uid}")
def book(request):
    title = books.get(request.route.params["uid"])
    if title is None:
        raise HTTPError(404, "No such book.")
    return Response.json({"title": title})


assert client.get("/books/1").json == {"title": "Dune"}
assert client.get("/books/2", status=404).text == "No such book."
```

To return some data, and let a decorator make the response, see
[the formats](../../core/docs/formats.md).

## Concepts

### Answering or refusing

This is the most important choice of a view, because it decides what is saved:

|                              | `return Response(400)` | `raise HTTPError(400)` |
|------------------------------|------------------------|------------------------|
| What the client receives     | a 400                  | a 400                  |
| The HTTP session             | saved                  | not saved              |
| The SQL session of `wolfsgi.sql`| committed              | not committed          |
| The mails of `PostOffice`    | sent                   | not sent               |

A form shown again with its errors is an answer: the flash messages it used
must be saved. A missing object or a forbidden action is a refusal. A
`HTTPError` can be raised at any depth, by a function that knows nothing about
the response.

An unexpected error is a refusal too: the client receives a 500, which tells
nothing about the error. See [the errors](nodes.md#the-errors).

### Which class to use

In the views of an application, use `Response`. In a package that several
applications share, use `request.response_cls`: the application may have its
own class.

```python
from wolfsgi.wsgi import Request


class SafeResponse(Response):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.headers.setdefault("X-Content-Type-Options", "nosniff")


class SafeRequest(Request):
    response_cls = SafeResponse


safe = Application(request_cls=SafeRequest)


@safe.resolver.router.register("/")
def index(request):
    return request.response_cls.html("<p>Hello</p>")


assert TestApp(safe).get("/").headers["X-Content-Type-Options"] == "nosniff"
```

To add a header to all the responses, whatever their class, write a
[middleware](middlewares.md).

### A faster response

For a small answer, about half of the time of a request goes to `Response`, that
checks its headers and lets the middlewares change them. A class of your own can
wait until something needs them:

```python
from collections.abc import Mapping
from functools import cached_property
from http import HTTPStatus
from kettu.response import ResponseHeaders


class FastResponse(Response):
    """Its headers are sent as they are, unless something reads them."""

    def __init__(self, status=200, body=None, headers=None):
        self.status = HTTPStatus(status)
        self.body = body
        self.given = headers or ()

    @cached_property
    def headers(self):
        return ResponseHeaders(self.given).copy()

    def __call__(self, environ, start_response):
        if (
            "headers" in self.__dict__
            or not isinstance(self.body, bytes)
            or environ["REQUEST_METHOD"] == "HEAD"
        ):
            return super().__call__(environ, start_response)
        given = self.given
        start_response(f"{self.status.value} {self.status.phrase}", [
            *(given.items() if isinstance(given, Mapping) else given),
            ("content-length", str(len(self.body)))])
        return [self.body]
```

A view can return it, and it can be the `response_cls` of an application. The
middlewares and the cookies work as usual:

```python
@route("/ping")
def ping(request):
    return FastResponse(200, b"pong", {"Content-Type": "text/plain"})


@route("/ping-cookie")
def ping_cookie(request):
    response = ping(request)
    response.cookies.set("theme", "dark")
    return response


assert client.get("/ping").text == "pong"
assert "theme=dark" in client.get("/ping-cookie").headers["Set-Cookie"]
```

The headers that are given are neither checked nor merged: never put a value
that comes from the client in them, and don't give a `Content-Length`. Once
something reads the headers, like a cookie, `CORS`, `FastResponse.json` or
`@responds`, it is a little slower than `Response`.

### The format of the errors

`Response.error` makes the answers to the errors, in plain text. An application
uses the one of its own class: override it, and all its errors change, from the
404 of the resolver to the unexpected 500. For an API in JSON:

```python
class ApiResponse(Response):

    @classmethod
    def error(cls, status, body=None, *, headers=None):
        if isinstance(body, bytes):  # That of a HTTPError.
            body = body.decode()
        return cls.json({"error": body}, status=status, headers=headers)


class ApiRequest(Request):
    response_cls = ApiResponse


api_app = Application(request_cls=ApiRequest)
answer = TestApp(api_app).get("/unknown", status=404)
assert answer.json == {"error": "Nothing matches the given URI"}
```

- It also answers when something is broken: it should depend on nothing, neither
  the services nor a template. For a page, or for a single type of error,
  register [a handler](nodes.md#the-errors).
- A `Mapping`, `TrustedHosts` and the static files are not part of the
  application: they keep the plain text.

### The headers and the cookies

`response.headers` is a mapping whose names are case-insensitive. The most
common ones are also attributes, which convert their value:

```python
from datetime import datetime, timezone


@route("/report")
def report(request):
    response = Response.html("<p>Report</p>")
    response.headers.cache_control = "private, max-age=60"
    response.headers.last_modified = datetime(2026, 12, 25, tzinfo=timezone.utc)
    response.headers.add("Vary", "Accept")
    response.cookies.set("theme", "dark", httponly=True)
    return response


answer = client.get("/report")
assert answer.headers["Last-Modified"] == "Fri, 25 Dec 2026 00:00:00 GMT"
assert client.cookies["theme"] == "dark"
```

`headers.add` merges the values of a header that is a list, and
`headers[name] = value` replaces it. The headers given to a response are
copied: a constant can be shared.

The `Content-Length` is computed, unless the body is a stream.

### Streaming

The body can be an iterator of bytes. It is sent as it is produced, without a
`Content-Length`:

```python
@route("/export")
def export(request):
    def rows():
        for uid, title in books.items():
            yield f"{uid},{title}\n".encode()

    return Response(200, rows(), {"Content-Type": "text/csv"})


assert client.get("/export").text == "1,Dune\n"
```

It must be an *iterator*: a list raises a `TypeError`.

**The services of the view are closed before the stream is read.** What it
needs has to be read in the view, or the stream opens its own services: see
[streaming a response](../../core/docs/services.md#streaming-a-response).

### Sending a file

`FileWrapperResponse` sends a file, given by its path. The server may do it by
itself, without going through Python:

```python
from pathlib import Path
from kettu.headers import ContentDisposition
from wolfsgi.wsgi import FileWrapperResponse


Path("invoice.txt").write_text("42 EUR")


@route("/invoice")
def invoice(request):
    response = FileWrapperResponse(Path("invoice.txt"), headers={
        "Content-Type": "text/plain",
    })
    response.headers.content_disposition = ContentDisposition(
        "attachment", "facture n°42.txt")
    return response


answer = client.get("/invoice")
assert answer.text == "42 EUR"
assert answer.headers["Content-Length"] == "6"
```

`ContentDisposition` gives the name under which the browser saves the file. It
accepts any name, even one given by a user.

A client can ask for a part of the file, with the `Range` header: this is how
a browser resumes a download, or moves in a video. It is answered when the
response is sent, there is nothing to do in the view:

```python
answer = client.get("/invoice", headers={"Range": "bytes=3-"}, status=206)
assert answer.text == "EUR"
assert answer.headers["Content-Range"] == "bytes 3-5/6"

answer = client.get("/invoice", headers={"Range": "bytes=6-"}, status=416)
assert answer.headers["Content-Range"] == "bytes */6"
```

- To resume a download, a browser needs to know that the file is still the
  same. Give an ETag that is not weak, or a `Last-Modified`: if they have
  changed, the whole file is sent.
- The `Accept-Ranges` header decides. A `Path` has `bytes`. With `none`, the
  file is always sent whole: do it if the view counts the downloads, as a
  client can ask for several parts.
- An open file is always sent whole, as its content is often made for each
  request. If it is always the same, give it `Accept-Ranges: bytes`.
- Several parts that don't touch give the whole file.

The body can also be a file that is already open, like a `BytesIO`, or what a
storage gives instead of a path. It is sent from its current position, and
closed with the response. It must have `seek`, that also tells its size:

```python
@route("/stored")
def stored(request):
    return FileWrapperResponse(Path("invoice.txt").open("rb"), headers={
        "Content-Type": "text/plain",
        "Accept-Ranges": "bytes",
        "ETag": '"v1"',
    })


answer = client.get("/stored", headers={
    "Range": "bytes=3-", "If-Range": '"v1"'}, status=206)
assert answer.text == "EUR"
```

The Content-Type is not guessed. For the static files of a site, use
[`ResourceManager`](components.md#static-files-resourcemanager).

### After the response

There is nothing to register on a response, as what has to be done later depends
on something else:

- **Closing what the body uses**, such as a file or a connection: the server
  calls `close()` on the body, if it has one, even if the client left. For a
  generator that has started, this runs its `finally`.
- **Doing something once the data is saved**, such as calling another
  application: use a service closed in
  [`Phase.AFTER_COMMIT`](../../core/docs/services.md#the-closing-phases), as
  below.
- **A task that is long, or that must not be lost**: use a queue.

This service keeps some functions, and calls them after the SQL commit:

```python
from contextlib import contextmanager
from wolfsgi.core.container import Phase, closing


class AfterCommit(list):
    """What to call once the data is saved."""


@closing(Phase.AFTER_COMMIT)
@contextmanager
def after_commit():
    tasks = AfterCommit()
    yield tasks
    # Not reached if the request, or its commit, has failed.
    for task in tasks:
        task()


app.services.register_factory(AfterCommit, after_commit)
accounts = []


@route("/register/{name}", methods=["POST"])
def register(request):
    name = request.route.params["name"]
    request.get(AfterCommit).append(lambda: accounts.append(name))
    if name == "admin":
        raise HTTPError(400, "This name is taken.")
    return Response.redirect("/welcome")


client.post("/register/ana", status=303)
client.post("/register/admin", status=400)
assert accounts == ["ana"]
```

If a task raises an error, the client receives a 500, **but the data is already
saved**: it must be possible to run the task again. The client waits for the
tasks. If it must not, give them to a `ThreadPoolExecutor`, with
`executor.submit(task)`. Their errors are then hidden, unless they log them, and
those that are not finished are lost if the server is killed.

## API

### `wolfsgi.wsgi.Response`

- `Response(status=200, body=None, headers=None)`: the body is a `str`, encoded
  in UTF-8, some `bytes`, an iterator of `bytes`, or `None`. The headers are a
  mapping or an iterable of pairs. **There is no default Content-Type**: the
  constructors below set it.

- `Response.html(body, *, status=200, headers=None)`: HTML in UTF-8. Nothing is
  escaped: use `html.escape` for what comes from a user, or a
  [template](rendering.md), which does it.

- `Response.json(data, *, status=200, headers=None)`: the data, serialized by
  `orjson`. It accepts dates and UUIDs.

- `Response.redirect(location, *, status=303, headers=None)`: the default is a
  `303 See Other`: the browser follows it with a GET, even after a POST. A
  status that is not a redirection raises a `ValueError`.

- `Response.error(status, body=None, *, headers=None)`: the description of an
  error, in plain text unless the headers have another Content-Type. Without a
  body, this is the description of the status. It is an answer: in a view,
  [raise a `HTTPError`](#answering-or-refusing) to refuse.

- `Response.from_httperror(error)`: `Response.error`, with the status, the body
  and the headers of a `HTTPError`.

| Attribute  | |
|------------|---|
| `status`   | a `http.HTTPStatus` |
| `body`     | as it was given |
| `headers`  | a `ResponseHeaders` of kettu |
| `cookies`  | the same as `headers.cookies`. `cookies.set(name, value, **options)` adds one |

- `get_content()`: the whole body in bytes, or `None` for a stream.

- `close()`: close the body, if it is a stream or a file that is not sent: for a
  HEAD, or a status without a body. Otherwise, the server closes it.

A response is a WSGI application: it is called with `environ` and
`start_response`. For a HEAD, it sends its headers without its body.

### `wolfsgi.wsgi.FileWrapperResponse`

- `FileWrapperResponse(body, status=200, headers=None, *, block_size=65536)`:
  the body is a `pathlib.Path`, that is opened when the response is sent, or an
  open binary file.

- `select_part(headers, method)`: become a 206 or a 416, if the
  [headers of the request](request.md) ask for a part of the file. It is called
  when the response is sent.

- `part`: the offset and the length of what is sent, or `None` for the whole
  file.

### `kettu.exceptions.HTTPError`

- `HTTPError(status, body=None, headers=None)`: without a body, the description
  of the status is sent. The body is a plain text, unless the headers have
  another Content-Type.

```python
@route("/api")
def api(request):
    raise HTTPError(
        401, '{"error": "token"}',
        {"Content-Type": "application/json", "WWW-Authenticate": "Bearer"})


assert client.get("/api", status=401).json == {"error": "token"}
```

### `wolfsgi.core.abc.response.ResponseProtocol`

The contract of a response, for the middlewares and the reusable packages.
