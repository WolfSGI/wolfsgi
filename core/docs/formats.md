# Formats

A format writes some data: in JSON, in CSV, or in one of yours. With
`@responds`, a view returns its data and doesn't build the response itself.

```python
from kettu.exceptions import HTTPError
from webtest import TestApp
from wolfsgi.core import formats
from wolfsgi.core.decorators import responds
from wolfsgi.wsgi import Application, Response


app = Application()
client = TestApp(app)
route = app.resolver.router.register

HEROES = [
    {"name": "Ana", "age": 30, "notes": "secret"},
    {"name": "Zorro", "age": 107, "notes": "secret"},
]


@route("/heroes")
@responds(formats.JSON)
def heroes(request):
    return [{"name": hero["name"]} for hero in HEROES]


answer = client.get("/heroes")
assert answer.content_type == "application/json"
assert answer.json == [{"name": "Ana"}, {"name": "Zorro"}]
```

Nothing here is required: a view can always return a `Response` that it made.

## Concepts

### The formats of wolf

| Format | What the view returns | Options |
|--------|-----------------------|---------|
| [`formats.JSON`](#json) | a dict or a list | |
| [`formats.CSV`](#csv)   | some rows | `columns`, `delimiter` |
| [`formats.Raw`](#raw)   | a body that is already written | `content_type`, required |
| [`formats.HTML`](../../wsgi/docs/rendering.md#two-decorators) | a page | `resources` |

`HTML` depends on what wolf has for the pages: it is only in `wolfsgi.wsgi`.
The others work on the two kinds of servers:

| | `formats` | `responds` |
|-|-----------|------------|
| `wolfsgi.wsgi` | `wolfsgi.wsgi.rendering`, which adds `HTML` | `wolfsgi.wsgi.rendering` |
| `wolfsgi.asgi` | `wolfsgi.core` | `wolfsgi.asgi.decorators`, for `def` and `async def` views |

A view is written in the same way for both:

```py
from wolfsgi.asgi.decorators import ondemand, responds
from wolfsgi.core import formats


@route("/heroes")
@responds(formats.JSON)
@ondemand
async def heroes(client: ApiClient):
    return await client.fetch("/heroes")
```

### Some data, or a `Response`

A view under `@responds` returns one of these:

- **some data**: it is written in the format, and sent with the `status` of the
  decorator, a 200 by default;
- **a `Response`**: it is left untouched, whatever its status, its body and its
  headers.

There is no third case. A tuple, for instance, is some data like any other.

```python
@route("/heroes", methods=["POST"])
@responds(formats.JSON, status=201)
def add_hero(request):
    name = request.data.json["name"]
    if any(hero["name"] == name for hero in HEROES):
        return Response.redirect("/heroes")
    HEROES.append({"name": name, "age": 0, "notes": ""})
    return {"name": name}


assert client.post_json("/heroes", {"name": "Bob"}, status=201).json == {
    "name": "Bob"}
assert client.post_json("/heroes", {"name": "Bob"}).status_int == 303
```

A view that refuses to answer raises a `HTTPError`, as always: the formats have
no part in it. See
[answering or refusing](../../wsgi/docs/response.md#answering-or-refusing).

`@responds` only sets the status, the body and the Content-Type. A view that
needs another header, or a second status,
[makes its `Response` with the format](#in-a-response-of-the-view).

### Nothing to send

With `None` in place of the format, the response has neither a body nor a
Content-Type. The view returns nothing:

```python
@route("/heroes/{name}", methods=["DELETE"])
@responds(None, status=204, responses={404: "Unknown hero."})
def delete_hero(request) -> None:
    for hero in HEROES:
        if hero["name"] == request.params["name"]:
            HEROES.remove(hero)
            return
    raise HTTPError(404)


assert client.delete("/heroes/Bob").status_int == 204
assert client.delete("/heroes/Bob", status=404)
```

- The status is still a 200 by default: tell the 204.
- A `Response` is left untouched, as with a format. Any other data is
  [an error](#some-data-of-the-wrong-type): a forgotten `return hero` is seen.
- There is no format, so there is no option.

### The place of `@responds`

From the top: `register`, `@responds`, `@renderer` for a page, `@ondemand`, then
the view. The middlewares of the `pipeline` are outside: they receive a
`Response`.

It works on a function and on a method:

```python
from wolfsgi.core.decorators import ondemand
from wolfsgi.core.resolvers import APIView
from wolfsgi.wsgi import Request


@route("/count")
class Count(APIView):

    @responds(formats.JSON)
    @ondemand
    def GET(self, request: Request):
        return {"path": request.path, "count": len(HEROES)}


assert client.get("/count").json == {"path": "/count", "count": 2}
```

### The other answers

`responses` tells what else a view can answer, by status. **It is only a
description**: wolf doesn't send it, and doesn't check it. It is there for a tool
that describes an API, such as [wolfsgi.openapi](../../openapi/README.md).

```python
@route("/heroes/{name}")
@responds(formats.JSON, responses={404: "Unknown hero."})
def show_hero(request):
    for hero in HEROES:
        if hero["name"] == request.params["name"]:
            return {"name": hero["name"], "age": hero["age"]}
    return Response.error(404)


assert client.get("/heroes/Ana").json == {"name": "Ana", "age": 30}
assert client.get("/heroes/Eve", status=404)
```

### The options

What follows the format is for the format: `@responds(formats.CSV,
delimiter=";")` makes a `formats.CSV(delimiter=";")`. This is done once, when the
module is imported, and a mistake is seen there:

```python
try:
    responds(formats.CSV, colums=("name",))
except TypeError as error:
    assert "colums" in str(error)
```

`status` and `responses` are those of `@responds`: a format can't have an option
with one of these names.

## The formats

### JSON

A dict or a list, written by [orjson](https://github.com/ijl/orjson). What they
contain can be a date, a UUID, an `Enum` or a dataclass:

```python
from datetime import date
from uuid import UUID


@route("/types")
@responds(formats.JSON)
def types(request):
    return {"born": date(1919, 8, 9), "id": UUID(int=1)}


assert client.get("/types").json == {
    "born": "1919-08-09", "id": "00000000-0000-0000-0000-000000000001"}
```

Anything else than a dict or a list is an error, `None` and a string included:
it is more often a forgotten `return` than an answer. For one of them, return
`Response.json("text")`.

### CSV

Some rows. Without `columns`, each one is a list of values:

```python
@route("/ages.csv")
@responds(formats.CSV)
def ages(request):
    return [[hero["name"], hero["age"]] for hero in HEROES]


assert client.get("/ages.csv").text == "Ana,30\r\nZorro,107\r\n"
```

With `columns`, each one is a dict. The columns are the first line, and the only
keys that are sent. A key that is missing gives an empty cell.

```python
@route("/heroes.csv")
@responds(formats.CSV, columns=("name", "age"), delimiter=";")
def export(request):
    return HEROES


answer = client.get("/heroes.csv")
assert answer.content_type == "text/csv"
assert answer.text == "name;age\r\nAna;30\r\nZorro;107\r\n"
```

- The rows can come from a generator, but the whole text is in memory before it
  is sent. For a large export, [stream it](#raw).
- The values are quoted if they have to be. **They are not made harmless for a
  spreadsheet**, that runs a cell starting with `=`, `+`, `-` or `@` as a
  formula. If the values come from the visitors and the file is for a
  spreadsheet, change them in the view.

### Raw

A body that is already written: a string, some bytes, or an iterator of bytes.
The format only gives its `content_type`:

```python
@route("/picture")
@responds(formats.Raw, content_type="image/svg+xml")
def picture(request):
    return '<svg xmlns="http://www.w3.org/2000/svg"/>'


assert client.get("/picture").content_type == "image/svg+xml"
```

With an iterator, the body is sent as it is produced:

```python
@route("/large.csv")
@responds(formats.Raw, content_type="text/csv; charset=utf-8")
def large(request):
    csv = formats.CSV()

    def rows():
        for number in range(3):
            yield csv.serialize([[number, number ** 2]]).encode()

    return rows()


assert client.get("/large.csv").text == "0,0\r\n1,1\r\n2,4\r\n"
```

- The services of the view are closed before the stream is read: see
  [streaming a response](services.md#streaming-a-response).
- In `wolfsgi.asgi`, it can be an async generator too.
- **For a file, return a `FileWrapperResponse`** rather than an open file. The
  server sends it by itself, and a client can resume a download. See
  [sending a file](../../wsgi/docs/response.md#sending-a-file).

### Some data of the wrong type

This is a mistake of the view, not of the client: a `TypeError` is raised, then
logged, and the client receives a 500, which tells nothing about it.

```python
@route("/wrong")
@responds(formats.JSON)
def wrong(request):
    return "a text"


assert client.get("/wrong", status=500)
```

In a test, call the format alone to see the error:

```python
try:
    formats.JSON().serialize("a text")
except TypeError as error:
    assert str(error) == "Unable to render type: <class 'str'>."
```

## Using a format without `@responds`

A format is an ordinary object. `serialize` needs neither a request nor an
application.

### For a file, a mail or a message

```python
from pathlib import Path


export = formats.CSV(columns=("name", "age"))

# The line ends are already those of the format.
Path("heroes.csv").write_text(
    export.serialize(HEROES), encoding="utf-8", newline="")

assert Path("heroes.csv").read_bytes() == (
    b"name,age\r\nAna,30\r\nZorro,107\r\n")
```

This is also how a background task sends an export by mail, or how a WebSocket
sends a message: `await socket.send(formats.JSON().serialize(data).decode())`.

### In a `Response` of the view

`@responds` can only give a status, and no header. A view that needs more makes
its `Response`, and shares the format: the data is written in the same way.

```python
from kettu.headers import ContentDisposition


@route("/download")
def download(request):
    response = Response(200, export.serialize(HEROES))
    response.headers.content_type = export.content_type
    response.headers.content_disposition = ContentDisposition(
        "attachment", "heroes.csv")
    return response


answer = client.get("/download")
assert answer.content_type == "text/csv"
assert answer.headers["Content-Disposition"].startswith("attachment")
```

The same goes for a second status. The one of `@responds` is for the data:

```python
as_json = formats.JSON()


@route("/heroes/{name}", methods=["PUT"])
@responds(formats.JSON, status=201)
def put_hero(request):
    name, age = request.params["name"], request.data.json["age"]
    for hero in HEROES:
        if hero["name"] == name:
            hero["age"] = age
            response = Response(200, as_json.serialize({"name": name}))
            response.headers.content_type = as_json.content_type
            return response
    HEROES.append({"name": name, "age": age, "notes": ""})
    return {"name": name}


assert client.put_json("/heroes/Eve", {"age": 20}).status_int == 201
assert client.put_json("/heroes/Eve", {"age": 21}).status_int == 200
```

For JSON, `Response.json(data, status=...)` does the same. The shared format is
useful as soon as it has some options, or when it chooses what is sent.

### The same view in two formats

`@responds` doesn't change the function under it: it can be used twice.

```python
def list_ages(request):
    return [{"name": hero["name"], "age": hero["age"]} for hero in HEROES]


route("/list")(responds(formats.JSON)(list_ages))
route("/list.csv")(
    responds(formats.CSV, columns=("name", "age"))(list_ages))

assert client.get("/list").json[0] == {"name": "Ana", "age": 30}
assert client.get("/list.csv").text.startswith("name,age\r\nAna,30\r\n")
```

This also makes the data easy to test: `list_ages(request)` is a list. When the
decorator is written above the view, it is `view.__wrapped__`.

## Writing a format

A format is a class with a `content_type` and a `serialize` method. Its options
are the arguments of its `__init__`.

```python
import orjson
from kettu.headers import ContentType


class JSONLines(formats.Format):
    """An object by line: a program can read them one at a time."""

    content_type = ContentType("application/x-ndjson", {})

    def __init__(self, *, fields=None):
        self.fields = fields

    def serialize(self, data):
        rows = data if self.fields is None else (
            {name: row[name] for name in self.fields} for row in data)
        return b"".join(
            orjson.dumps(row, option=orjson.OPT_APPEND_NEWLINE)
            for row in rows)


@route("/heroes.jsonl")
@responds(JSONLines, fields=("name",))
def lines(request):
    return HEROES[:2]


assert client.get("/heroes.jsonl").body == (
    b'{"name":"Ana"}\n{"name":"Zorro"}\n')
```

- **`serialize` returns a body**: a string, some bytes, or an iterator of
  bytes.
- **A format is shared by all the requests**, and by all the threads. It keeps
  its options, and nothing about a request.
- **`content_type` is a `ContentType`**, made once. When it depends on an
  option, set it in `__init__`, as `Raw` does with `ContentType.from_string`.
- It can inherit from one of those of wolf. To change how the JSON of an
  application is written, inherit from `formats.JSON`.

There is no list of the formats to complete: `formats` is a module, and
`@responds` accepts any class. Put yours in a module of the application, and
import them from there.

### When the request is needed

`@responds` calls `render(request, data)`, which calls `serialize(data)` by
default. Write `render` too if the body depends on the request: its host, its
language, one of its services.

Which one should do what?

| Method | What it does |
|--------|--------------|
| `serialize(data)` | Everything that only depends on the data. It is always written. |
| `render(request, data)` | What it adds from the request, before or after calling `serialize`. It is seldom needed. |

For instance, the URLs of a [sitemap](https://www.sitemaps.org/) are absolute.
The format writes the URLs that it receives, and only a request can complete
them:

```python
from xml.etree import ElementTree


class Sitemap(formats.Format):
    """The pages of a site, as `(url, date)`.

    In a view, these URLs are the paths in the application.
    """
    content_type = ContentType("application/xml", {})

    def serialize(self, data):
        root = ElementTree.Element(
            "urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
        for url, changed in data:
            page = ElementTree.SubElement(root, "url")
            ElementTree.SubElement(page, "loc").text = url
            ElementTree.SubElement(page, "lastmod").text = changed.isoformat()
        return ElementTree.tostring(root, encoding="utf-8")

    def render(self, request, data):
        site = request.application_uri
        return self.serialize([
            (site + path, changed) for path, changed in data])


@route("/sitemap.xml")
@responds(Sitemap)
def sitemap(request):
    return [("/heroes?a=1&b=2", date(2026, 12, 26))]


assert "<loc>http://localhost/heroes?a=1&amp;b=2</loc>" in client.get(
    "/sitemap.xml")

# From a script, that knows the address of the site.
written = Sitemap().serialize([("https://example.com/", date(2026, 12, 26))])
assert b"<loc>https://example.com/</loc>" in written
```

`formats.HTML` is made in this way: `serialize` gives the page, and `render` adds
the tags of its resources, whose URLs depend on the request.

## What a format doesn't do

- **It doesn't read what the client sends.** There is no `deserialize`: the
  parsers do it, according to the Content-Type of the request. See
  [the request](../../wsgi/docs/request.md).
- **It isn't chosen from the `Accept` header.** A view has a single format. To
  serve several, give each one [its own route](#the-same-view-in-two-formats).
- **It doesn't write the errors.** Those are made by
  [`Response.error`](../../wsgi/docs/response.md#the-format-of-the-errors), even
  under `@responds(formats.JSON)`.
- **It isn't added to another one.** With two `@responds`, the one under makes the
  response. The other one is ignored, with a warning.
- **It doesn't set the headers**, except the Content-Type, nor the status.

## API

### `wolfsgi.core.decorators`

- `responds(format, *, status=200, responses=None, **options)`: the format is a
  class, or `None` for a response without a body. The options are the arguments that make it. The `responses` are a
  description, by status: wolf doesn't use them.

  For an `async def` view, take the one of `wolfsgi.asgi.decorators`.

  It is a class. A `responds` has the `format`, that is an object or `None`, the
  `status` and the `responses`.
  - `responds.find(view, format=None, *, outermost=False)`: the `@responds` of a
    view, or `None`. It is found under the other decorators too, for the tools that
    describe an application. With a format, that is a class, it is only one of this
    format. With `outermost`, it is `None` if there is a decorator above it.
  - `responds.raw(view, *args, **kwargs)`: call a view without its outermost
    decorator, whatever it is. If this is `@responds`, this gives the content of
    the view, before the format. The decorators under it are called.

```python
decorated = responds(
    formats.CSV, columns=("name",), responses={403: "Not yours."})(list_ages)
answer = responds.find(decorated)
assert answer.format.columns == ("name",)
assert (answer.status, answer.responses) == (200, {403: "Not yours."})


@responds(formats.JSON)
def heroes(request):
    return ["Ana"]


assert responds.raw(heroes, None) == ["Ana"]
```

### `wolfsgi.core.formats`

- `Format`: the base class.
  - `content_type`: a `kettu.headers.ContentType`.
  - `serialize(data)`: the body, from the data alone. The only method to write.
  - `render(request, data)`: the body of a response. It calls `serialize`.
- `JSON()`: a `dict` or a `list`.
- `CSV(*, columns=None, delimiter=",")`: some rows, in UTF-8.
- `Raw(*, content_type)`: the data is the body.

`formats.HTML(*, resources=None)` is in `wolfsgi.wsgi.rendering`: see
[its documentation](../../wsgi/docs/rendering.md).
