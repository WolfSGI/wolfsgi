# wolfsgi.openapi

Validate what the views of an API receive, choose what they send, and describe
them with [OpenAPI](https://www.openapis.org/). It depends on `wolfsgi.core` and
on [pydantic](https://docs.pydantic.dev/), and works with `wolfsgi.wsgi` and
`wolfsgi.asgi`.

```python
from pydantic import BaseModel, Field
from webtest import TestApp
from wolfsgi.core.decorators import ondemand
from wolfsgi.core.resolvers.routing import RouteResolver
from wolfsgi.openapi import Model, OpenAPI, openapi, validated
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.rendering import formats, responds


app = Application(resolver=RouteResolver())
app.use(OpenAPI(title="Heroes", version="1.0", docs="/docs"))
client = TestApp(app)
route = app.resolver.router.register


class NewHero(BaseModel):
    name: str = Field(min_length=1)
    age: int = 0


class HeroOut(NewHero):
    id: int


class Hero(HeroOut):
    notes: str = "secret"


class Heroes(dict):
    """What is stored, by id."""


app.services.register_value(Heroes, Heroes())


@route("/heroes", methods=["POST"])
@responds(Model, type=HeroOut, status=201,
          responses={409: "This name is taken."})
@validated
@ondemand
def add_hero(new: NewHero, heroes: Heroes) -> Hero | Response:
    """Add a hero."""
    if any(hero.name == new.name for hero in heroes.values()):
        return Response.error(409, "This name is taken.")
    hero = Hero(id=len(heroes) + 1, **new.model_dump())
    heroes[hero.id] = hero
    return hero


answer = client.post_json("/heroes", {"name": "Ana", "age": 30}, status=201)
assert answer.json == {"name": "Ana", "age": 30, "id": 1}  # Without the notes.
assert client.post_json("/heroes", {"name": "Ana"}, status=409)
assert client.post_json("/heroes", {"name": ""}, status=422)
```

It is an ordinary view of wolf, with one more decorator. The description is
served on `/openapi.json`, and shown on `/docs`.

On an ASGI server, `ondemand` and `responds` come from `wolfsgi.asgi.decorators`.
The rest is the same, for a `def` as for an `async def`.

## Three parts

Each one is useful without the others.

| | What it does | |
|-|--------------|-|
| `@validated` | gives a view what the client sends, once validated | it acts |
| `Model`    | a [format](../core/docs/formats.md) for `@responds`: some JSON of a declared type | it acts |
| `OpenAPI`, `@openapi` | describe the views | **they only inform** |

As with the types of Python, nothing checks that a view does what it tells: the
`responses` are the responsibility of the developer.

## What a view receives

The type of a parameter tells what it is:

1. **a value** (`int`, `str`, `date`, `UUID`, an `Enum`, a `Literal`, a list of
   them): a variable of the route if it has this name, or else a parameter of
   the query;
2. **a model** of pydantic or SQLModel: the body, or the whole query for a GET,
   a HEAD or a DELETE;
3. **anything else** is left alone: a service, for the `ondemand` of wolf.

`@validated` goes above `@ondemand`. Without services, it is enough: the view is
given the request, then its parameters by name.

> Without `@validated`, `limit: int = 20` is always 20: `ondemand` finds no
> service of this type, and takes the default value.

The services are only opened for a valid request: a 422 opens no SQL session.

```python
from typing import Annotated, Literal


class Paging(BaseModel):
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0)


@route("/heroes")
@responds(Model, type=list[HeroOut])
@validated
@ondemand
def list_heroes(
        paging: Paging, heroes: Heroes,
        order: Literal["id", "name"] = "id") -> list[Hero]:
    """The heroes.

    They are sorted by `order`.
    """
    found = sorted(heroes.values(), key=lambda hero: getattr(hero, order))
    return found[paging.offset:paging.offset + paging.limit]


assert len(client.get("/heroes?limit=5&order=name").json) == 1
```

A constraint on a single value is a named type, beside the views:

```python
from kettu.exceptions import HTTPError


type Id = Annotated[int, Field(ge=1)]


@route("/heroes/{hero_id:digit}")
@responds(Model, type=HeroOut, responses={404: "Unknown hero."})
@validated
@ondemand
def get_hero(hero_id: Id, heroes: Heroes) -> Hero:
    """A single hero."""
    if hero_id not in heroes:
        raise HTTPError(404)
    return heroes[hero_id]


assert client.get("/heroes/1").json["name"] == "Ana"
```

### The errors

They are all given at once, in a 422:

```python
refused = client.get("/heroes?limit=500&order=age", status=422)
assert refused.content_type == "application/problem+json"
assert refused.json == {
    "status": 422, "title": "Unprocessable Content",
    "detail": "The request is not valid.",
    "errors": [
        {"in": "query", "name": "limit",
         "detail": "Input should be less than or equal to 100"},
        {"in": "query", "name": "order",
         "detail": "Input should be 'id' or 'name'"}]}
```

For a body, `pointer` tells the place: `{"in": "body", "pointer": "#/name"}`.

It is a `HTTPError`, `InvalidRequest`, with its own body. To answer otherwise,
register a handler: `app.errors.register(InvalidRequest)`. It has the `errors`.

A malformed body is still the 400 of wolf. A `ValidationError` raised by the
view itself stays a 500.

## What a view sends

`Model` turns what the view returns into its `type`: a `Hero` becomes a
`HeroOut`, whose fields are the only ones sent. The view is annotated with what
it really returns, and the type checker is happy.

A second status goes through the same format, in a `Response`:

```python
HERO = Model(type=HeroOut)


@route("/heroes/{hero_id:digit}", methods=["PUT"])
@responds(Model, type=HeroOut, status=201, responses={200: HeroOut})
@validated
@ondemand
def put_hero(hero_id: Id, new: NewHero, heroes: Heroes) -> Hero | Response:
    """Add a hero, or replace it."""
    is_known = hero_id in heroes
    hero = heroes[hero_id] = Hero(id=hero_id, **new.model_dump())
    if is_known:
        return Response(
            200, HERO.serialize(hero), {"Content-Type": "application/json"})
    return hero


assert client.put_json("/heroes/2", {"name": "Zorro"}).status_int == 201
assert client.put_json("/heroes/2", {"name": "Eve"}).status_int == 200
```

A `Response` is sent as it is: without `HERO`, the notes would be sent.

The other formats work too, with their Content-Type in the description:

```python
@route("/heroes.csv")
@responds(formats.CSV, columns=("id", "name"))
@ondemand
def export(heroes: Heroes) -> list[dict]:
    """All the heroes, for a spreadsheet."""
    return [hero.model_dump() for hero in heroes.values()]


assert client.get("/heroes.csv").text == "id,name\r\n1,Ana\r\n2,Eve\r\n"
```

## The description

Most of it is found where it already is:

| In the document | Comes from |
|-----------------|------------|
| path, method, variables | the route. `{id:digit}` is an integer, and gives a 404 |
| parameters, body, constraints | the signature |
| answer | `@responds`: its `status`, its `type`, the Content-Type of its format |
| the other answers | the `responses` of `@responds`: a text, or the type of their body |
| 400, 422 | what wolf and `@validated` can answer before the view |
| summary, description | the docstring |
| the need of a user, 401 | `NoAnonymous` and `Protected`, by path |
| `servers` | the `root_path`: a mounted application, or a proxy |

`@openapi` adds the rest: any member of an
[operation](https://spec.openapis.org/oas/v3.1.1.html#operation-object), as
OpenAPI names it. On an `APIView`, it is for all the methods, and each one can
replace a member:

```python
from wolfsgi.core.resolvers import APIView


@route("/teams/{name}")
@openapi(tags=["teams"], deprecated=True)
class Team(APIView):

    @responds(Model, type=dict[str, str])
    @validated
    @ondemand
    def GET(self, name: str) -> dict:
        """A team."""
        return {"name": name}

    @openapi(deprecated=False)
    @responds(None, status=204, responses={404: "Unknown team."})
    @validated
    @ondemand
    def DELETE(self, name: str) -> None:
        """Delete a team."""


paths = client.get("/openapi.json").json["paths"]
assert paths["/teams/{name}"]["get"]["deprecated"] is True
assert paths["/teams/{name}"]["delete"]["responses"]["204"] == {
    "description": "No Content"}
```

Without a format, there is no body to describe. `@openapi(responses=...)` is
written like the one of `@responds`, for a view that only makes its `Response`.

**Are described** the views that declare something: `@responds`, `@validated` or
`@openapi`. The format doesn't matter: a fragment of HTML can be a part of an API.
`@openapi(hidden=True)` leaves a view out, or a whole `APIView`.

In a site with many pages, make an application of the API, and mount it: it has
its own document, without the pages.

```python
assert paths["/heroes"].keys() == {"get", "post"}
assert paths["/heroes"]["post"]["responses"].keys() == {
    "201", "400", "409", "422"}
assert "text/csv;charset=utf-8" in paths["/heroes.csv"]["get"][
    "responses"]["200"]["content"]
assert "/docs" not in paths
```

## API

### `wolfsgi.openapi`

- `Model(*, type)`: a format. `type` is a model, or anything that pydantic
  accepts: `list[HeroOut]`, `dict[str, int]`.
- `validated`: a decorator, for any kind of view, sync or async, WSGI or ASGI.
- `openapi(**members)`: describe a view or an `APIView`. With `hidden=True`, it is
  left out.
- `OpenAPI(*, title, version, path="/openapi.json", docs=None, security={}, members={})`:
  a component to install.
  - `docs` is where to show Swagger UI, that the browser loads from a CDN, with
    its version and its hash.
  - `security` are the schemes, by name: `{"jwt": {"type": "http", "scheme":
    "bearer"}}`. The middlewares tell which paths need one.
  - `members` are merged in the document: `{"tags": [...], "info": {...}}`.
- `InvalidRequest`: a `HTTPError` 422. It has `errors`.

## What it can't describe

- A status decided in the view, such as a 404, if `responses` doesn't tell it.
- A permission in the `pipeline`: its 401 and 403.
- Uploads, streams, headers, cookies: with `@openapi(requestBody=...)`, by hand.
- The messages of a WebSocket. Its handshake is a GET, validated and described.
- Two routes with the same path and method but other requirements: only the
  first one is described.
- A mounted application: it has its own document.

## Limits

- Only `RouteResolver` is supported, not traject nor traversing.
- A service whose class is a pydantic model, such as the `BaseSettings`, would be
  taken for a body.
- pydantic converts what it can: `"3"` is accepted for an integer in a body.
- orjson, that reads the bodies, turns an integer of more than 64 bits into a
  float: a model refuses it, although its schema accepts it.

## The cost

**The description costs nothing for a request**: with `OpenAPI` and `@openapi`, or
without them, the same view takes the same time. What acts, without a server,
medians in µs ("by hand" is wolf without this package, with the same checks and
the same fields written in the view):

| | WSGI by hand | WSGI typed | ASGI by hand | ASGI typed | FastAPI |
|-|-|-|-|-|-|
| no input | 19 | 19 | 28 | 27 | 47 |
| a value | 25 | 25 | 34 | 34 | 64 |
| a model in the query | 26 | 29 | 35 | 36 | 82 |
| a JSON body | 41 | 41 | 50 | 51 | 74 |
| answer: an object | 20 | 22 | 28 | 30 | 48 |
| answer: a list of 100 | 36 | 51 | 45 | 60 | 77 |
| answer: a 204 | 14 | 16 | 21 | 23 | 51 |

## An example

[The `openapi` example](../examples/asgi/openapi/app.py) is a complete API: async
views, a SQL database, tokens. [The same one](../examples/wsgi/openapi/app.py)
exists for a WSGI server.
