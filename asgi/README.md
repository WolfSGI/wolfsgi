# wolfsgi.asgi

The applications of [wolf](../README.md) on an ASGI server, for APIs. It shares
`wolfsgi.core` with `wolfsgi.wsgi`, and doesn't need the latter.

```python
from wolfsgi.asgi import Application, WebSocketResponse
from wolfsgi.asgi.decorators import ondemand, responds
from wolfsgi.core import formats

app = Application()
router = app.resolver.router


@router.register("/heroes")
@responds(formats.JSON)
@ondemand
async def heroes(client: ApiClient):       # An async service.
    return await client.fetch("/heroes")


@router.register("/visits")
@responds(formats.JSON)
@ondemand
def visits(sqlsession: Session):           # A sync SQL session, in a thread.
    return {"total": count(sqlsession)}


@router.register("/chat")
async def chat(request):
    async def talk(socket):
        async for message in socket:
            await socket.send(f"wolf heard: {message}")

    return WebSocketResponse(talk)
```

The [api example](../examples/asgi/api/app.py) is a complete application.
`@responds` and the formats have [their own page](../core/docs/formats.md). The
SQL sessions, sync and async, are those of
[wolfsgi.sql](../sql/README.md).

## The rules

- **An `async def` view runs in the event loop, a `def` view in a thread.** What
  blocks belongs to a `def` view: a SQL session, a file. In an async view, it
  would stop all the other requests.
- **The middlewares are async**: `response = await handler(request)`. One made
  for WSGI is not refused, but does its work before the view has answered: the
  `HTTPSession` of `wolfsgi.wsgi` silently saves nothing.
  `wolfsgi.asgi.middlewares` has `CORS`, `HTTPSession`, `NoAnonymous` and
  `Protected`.
- **The services are closed by phase, as in wolf**, whether they are async or
  not. The sync ones are closed in a thread. A service that fails is a 500.
- **An async view has `await request.aget(...)`** for any service, and for the
  `Data`. There, `request.get` only gives the sync services. A sync view uses
  `request.get` for all of them, and `request.data`: its thread waits.
- **A service that uses an async one is async too.**
- **The sources of `authsources` can be async**, with the `SessionAuthenticator`
  of `wolfsgi.asgi.auth`. A sync action runs in a thread: those that exist can be
  used. `await authenticator.challenge(...)`, but `remember` and `forget` are
  not awaited.
- **A cancelled request waits for its thread** before its services are closed.
- **The views and the closings have their own threads**, apart from those of
  asyncio that `in_thread` uses. With the same ones, views waiting for a
  connection would leave no thread to give one back.
- **The store of the HTTP sessions is async or not.** A `Store` of http_session
  runs in a thread. An `AsyncStore` is awaited, like the `AsyncRedisStore` of
  `http_session_redis`, that `pip install wolfsgi.asgi[redis]` adds. In an async
  view, `await request.aget(Session)` or `@ondemand` read the HTTP session
  first. With `request.get`, a sync store blocks the loop, and an async one is
  an error.
- **A stream is stopped when the client leaves**, where it waits. Its services
  are told about it. [The server-sent events](#server-sent-events) are one.
- **A part of a file can be asked for**, with the `Range` header. The rules are
  [those of `wolfsgi.wsgi`](../wsgi/docs/response.md#sending-a-file): a
  `FileWrapperResponse` of a `Path` answers with a 206 or a 416, unless it has
  `Accept-Ranges: none`. So does an open file that has `Accept-Ranges: bytes`. The file is read in a thread, and closed when the
  client leaves.
- **What has to be done once the data is saved is a service** closed in
  `Phase.AFTER_COMMIT`, as
  [with `wolfsgi.wsgi`](../wsgi/docs/response.md#after-the-response).
- **A WebSocket is a GET** whose view returns a `WebSocketResponse`. The
  middlewares, the HTTP session and the user are those of any request, and a
  `HTTPError` refuses the connection. The conversation starts once the services
  are closed, as a stream does.
- **A WebSocket opened by the page of another site is refused**: CORS doesn't
  protect it. `WebSocketResponse(talk, origins=("https://app.example.com",))`
  accepts one more.
- **There is no login page.** `NoAnonymous` and `Protected` answer with a 401
  and a `WWW-Authenticate` header, `Bearer` by default. With
  `challenge='Basic realm="Heroes"'`, a browser asks for the password: the
  `BasicPreflight` that reads it is
  [in the documentation of `wolfsgi.wsgi`](../wsgi/docs/middlewares.md#without-a-login-page-basic).
  It runs in a thread, and so needs a `Challenge` action that is not async.
- `on_init` is sent by the lifespan of the server. The registry of the services
  is closed at the end.

## The objects of a path

The [`TrajectResolver`](../core/docs/resolvers.md#trajectresolver) of
`wolfsgi.asgi.traject` finds an object from the path, then a view for its class.
Its factories can be async, as the views:

```python
from sqlalchemy.ext.asyncio import AsyncSession
from wolfsgi.asgi import Application, Response
from wolfsgi.asgi.traject import TrajectResolver

app = Application(resolver=TrajectResolver())


@app.resolver.contexts.register(Application, "/folders/{folder_id}")
async def get_folder(request, root, *, folder_id: str) -> Folder:
    sqlsession = await request.aget(AsyncSession)
    return await sqlsession.get(Folder, folder_id)


@app.resolver.views.register(Folder, "/", name="view")
async def view_folder(request, *, context):
    return Response.json({"title": context.title})
```

- **The rule is that of the views**: an `async def` factory runs in the loop, a
  `def` one in a thread. The two can follow each other in a path. One that only
  reads some memory is faster as `async def`: it does without the thread.
- A factory that returns `None` is a 404.
- A factory can put something in `request.extra`, for the
  [requirements](../core/docs/resolvers.md#a-view-for-a-state-of-the-object) of
  the views: they are checked after it, even if it is async.
- **`ContextRegistry` and `ViewRegistry` come from `wolfsgi.asgi.traject` too.**
  Those of `wolfsgi.core` can be merged with them, with `|` or `|=`: their
  functions are then awaited, in a thread if they are `def`. A `Router` of
  `wolfsgi.core` can be merged with the one of `wolfsgi.asgi` in the same way.
- **The consumers of the
  [`TraversingResolver`](../core/docs/resolvers.md#traversingresolver) stay
  synchronous**, and run in the loop: they are made for objects in memory.
  Given the `ViewRegistry` of `wolfsgi.asgi.traject`, its views follow the rule:
  `TraversingResolver(views=ViewRegistry())`.

The [traject example](../examples/asgi/traject/app.py) has folders and documents,
in a SQL database.

## Which services in which view

All those of `wolfsgi.core` can be used in both kinds of views. In an `async def`
one, some of them ask for a precaution:

| Service | In an `async def` view |
| --- | --- |
| `BaseApplication`, `BaseRequest`, `Query`, `Cookies`, `Params`, `Extra`, `MatchedRoute` | `request.get` |
| `Data` | `await request.aget(Data)`: the body has to be received |
| The HTTP session | `await request.aget(Session)`, before anything that uses it: `authenticator.remember` and `forget` do |
| `Mailman` | `request.get`. An attachment given by its path is read at once, and blocks the loop: read a large one with `in_thread` first |
| `Locale`, `Translator` | `request.get` |

`@ondemand` awaits what has to be. The mails are sent in a thread, after the
answer of the view. For the components of other packages:

- **A sync SQL session belongs to a `def` view.** In an async one, each query
  stops all the requests, and so does waiting for a connection.
  The async one is `wolfsgi.sql.asyncio`.
- **A sync service is not closed in the thread that created it.** A `Lock` can be
  released there, a `RLock` can't. A SQLite database in memory doesn't work with
  the `SQLDatabase` of `wolfsgi.sql`: use a file.
- **What is tied to the current thread, like the `transaction` module, needs an
  async middleware of its own.**

## Raw or parsed headers

As [with WSGI](../wsgi/docs/request.md#raw-or-parsed-headers),
`request.headers.content_type` is parsed and checked, and
`request.headers.get("Content-Type")` is the text that was received. The `Data`
needs the parsed ones. An API that only receives small JSON bodies can do
without it:

```python
import orjson
from kettu.exceptions import HTTPError


@router.register("/fast", methods=["POST"])
@responds(formats.JSON)
async def fast(request):
    kind = request.headers.get("Content-Type", "").partition(";")[0]
    if kind.strip().lower() != "application/json":
        raise HTTPError(415)
    body = b""
    async for chunk in request.body:
        body += chunk
        if len(body) > 100_000:
            raise HTTPError(413)
    try:
        data = orjson.loads(body)
    except orjson.JSONDecodeError:
        raise HTTPError(400, "Unparsable JSON body.")
    return {"received": data}
```

This saves about 20 µs for each request, a third of its time without the server:
a SQL query takes much longer. The three checks were made by the `Data`: keep
them. Without the first one, the form of another site can send some JSON as
`text/plain`, and the browser adds the cookies. `request.body` can only be read
once: the `Data` is not available afterwards.

## Server-sent events

A page follows some events with the `EventSource` of the browser, over HTTP and
in one direction. A generator makes them:

```python
import asyncio
from wolfsgi.asgi import Application, Response
from wolfsgi.asgi.events import EventStream, sse

app = Application()


@app.resolver.router.register("/countdown")
async def countdown(request):
    last = int(request.headers.get("Last-Event-ID", 4))
    if last == 1:
        return Response(204)                   # It is over: don't come back.

    async def numbers():
        for number in range(last - 1, 0, -1):
            yield sse({"left": number}, event="number", id=number)
            await asyncio.sleep(1)

    return EventStream(numbers())
```

- **`sse(data)` writes an event.** A dict or a list is sent in JSON, some text or
  some bytes as they are. `event` is the name that the page listens to,
  `message` if it is not given. An `event` or an `id` on several lines is a
  `ValueError`.
- **`EventStream` is a `Response`**: `@responds` leaves it untouched. Its headers
  keep the events out of the caches, and out of the buffers of nginx.
- **A comment is sent every 15 seconds**, that the browser ignores: a proxy
  closes a connection that stays silent, nginx after 60 seconds.
  `EventStream(events, keep_alive=5)` changes it.
- **The browser comes back when the stream ends**, whatever the reason, after
  `retry` milliseconds if an event told it. It sends the `id` of the last event
  in `Last-Event-ID`: start again from there. Only another status than 200
  stops it, such as a 204.
- **The services of the request are closed before the first event.** A stream
  opens its own, with `async with request.bind(app.services):` in the generator.
  They are closed when the client leaves.
- **An open stream delays the stop of the server**: see
  [In production](#in-production).

With `wolfsgi.openapi`, the view is described by
`@openapi(responses={200: {"content": {"text/event-stream": {}}}})`.

## The errors

They are described in JSON, as the RFC 9457 defines it, with the
`application/problem+json` type:

```json
{"status": 404, "title": "Not Found", "detail": "Nothing matches the given URI"}
```

A `HTTPError` with its own `Content-Type` is sent as it is. The handlers are
[those of `wolfsgi.wsgi`](../wsgi/docs/nodes.md#the-errors), by type of error or by
status:

```python
from wolfsgi.asgi import Response


@app.errors.register(IntegrityError)        # That of SQLAlchemy.
def conflict(request, error):
    return Response.error(409, "It already exists.")


@app.errors.register(404)
async def not_found(request, error):
    return Response.error(404, "Unknown.", path=request.path)
```

- An `async def` handler runs in the loop, a `def` one in a thread.
- A handler can be [for several errors](../wsgi/docs/nodes.md#one-handler-for-several-errors).
- **`Response` comes from `wolfsgi.asgi`**: its `error` differs from the one of
  `wolfsgi.wsgi`, which gives a plain text. The arguments that have a name, as
  `path` here, are added to the JSON. Override it, in the `response_cls` of the
  request, to give another format to all the errors.
- **A handler is called once the services are closed**: the SQL transaction is already
  cancelled, and `request.get` can't be used. It is also given the error of a
  refused SQL commit. To keep the transaction, the view has to catch the error.
- An error that has a handler is expected: it is logged as `debug`, and
  `on_error` is not sent. The other ones are a 500, logged as `critical`. A
  handler of `Exception` or of 500 replaces the answer, and changes nothing
  else.
- If a handler fails, no other one is tried: the answer is the default 500.
- A service that fails while it is closed is always logged as `critical`, even
  if a handler answers.
- `common | mine` has the handlers of both, and `mine` comes first. A mounted
  application has its own.
- **Don't register the `ValidationError` of pydantic without care**: it is also
  raised when the application itself is wrong, which is not a 422.

[The constraints of prejudice](../wsgi/docs/nodes.md#the-constraints-of-a-view)
protect an `async def` view as any other one:

```python
from prejudice import HTTPConstraintError, constrained


def has_api_key(request, **kwargs):
    if request.headers.get("X-Api-Key") != "secret":
        raise HTTPConstraintError("The API key is not valid.", status=403)


@app.resolver.router.register("/orders")
@constrained(has_api_key)
async def orders(request):
    return Response.json([])
```

- **A constraint runs where the view does**: in the loop for an `async def` view,
  where it must not block, and in the thread of a `def` one. In a `pipeline`, it
  always runs in the loop.
- A constraint can't be `async def`: prejudice refuses it with a `TypeError`.

## Mounting other applications

The sinks answer first, as with WSGI: without the request, the middlewares nor the
services of the application. They are ASGI applications, of any framework:

```python
from wolfsgi.asgi import Mapping

app.sinks["/shop"] = shop
app.sinks["/v1"] = Mapping({"/blog": blog, "/wiki": wiki})
```

- The longest path wins, and a name is always whole: `/shop` doesn't match
  `/shopping`.
- **The path is the one of the ASGI norm**: for `/shop/cart`, the mounted
  application receives the whole path, and `/shop` as its `root_path`.
- `//shop/cart` and `/./shop/cart` are under `/shop` too: the application
  receives `/shop/cart`.
- **The lifespan of the server is given to them.** They are started after
  `on_init`, in their order, and stopped in the reverse order, before the
  services are closed. An application under several paths is started once.
- One that has no lifespan is allowed by the norm: it raises an error, or
  returns. This is logged as an `info`, with the error. One that answers
  `lifespan.startup.failed` stops the start of the server.
- Each one has its own `scope["state"]`: two of them can use the same names.
- The WSGI applications can't be mounted here.

## Behind a proxy

```python
from kettu.proxy import TrustedProxies
from wolfsgi.asgi.hosts import TrustedHosts
from wolfsgi.asgi.proxy import ProxyMiddleware

asgi_app = ProxyMiddleware(
    TrustedHosts(app, hosts=("example.com",)), TrustedProxies(x_host=1))
```

They take the arguments of those of `wolfsgi.wsgi`, and wrap any ASGI
application. Their rules are the same: `ProxyMiddleware` is only safe behind a
proxy that sets the `X-Forwarded-*` headers, and is outside. Only
`X-Forwarded-For` and `X-Forwarded-Proto` are read by default: ask for the
others, as `x_host` here, if your proxy sets them. What differs with ASGI:

- The WebSockets are checked too, and their scheme is `wss` behind `https`.
- `X-Forwarded-Prefix` is added to the path, as the norm asks: the proxy has to
  remove it.
- The `server` of the scope stays that of the server: the host is in the `Host`
  header. Without this header, `X-Forwarded-Port` is ignored.

## In production

**Set the level of the log**, as with WSGI: without it, structlog prints a line
for each 404, that takes a large part of the time of the answer. The reasons are
[the same](../wsgi/docs/README.md#in-production). Where the application is
made:

```python
import logging
import structlog

structlog.configure(
    wrapper_class=structlog.make_filtering_bound_logger(logging.INFO))
```

**The threads are not those of the server**:

```
granian --interface asgi --access-log example:app
```

- Don't give `--blocking-threads`: it is for WSGI, and granian refuses more than
  one with ASGI.
- The `def` views have 40 threads of their own, in each process. Those that use
  the `Session` of `wolfsgi.sql` share its 15 connections: the others wait for
  one, and fail after 30 seconds.
- The `async def` views have no such limit: hundreds of them can wait at the
  same time. With the `AsyncSession`, the pool is the limit, 15 connections by
  default too. `AsyncSQLDatabase(url, pool_size=50)` allows more.
- `--workers` starts several processes, each with its own threads and its own
  pools: the database has to accept them all.
- `--access-log` writes a line for each request, the 404 included. It is off by
  default.
- `--workers-kill-timeout 10` is needed with streams that don't end: without it,
  granian waits for them when it stops, as long as a client stays. The process
  is then killed: the `finally` of these streams are not run.

## Testing

`httpx` calls an application without any server, and `httpx-ws` opens its
WebSockets. `running` starts the application, and stops it at the end: what is
mounted, the SQL tables and the connections are ready.

```python
import pytest
from httpx import AsyncClient
from httpx_ws import aconnect_ws
from httpx_ws.transport import ASGIWebSocketTransport
from wolfsgi.asgi.lifespan import running


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    app = create_app()
    async with running(app), AsyncClient(
            transport=ASGIWebSocketTransport(app),
            base_url="http://test") as client:
        yield client


@pytest.mark.anyio
async def test_chat(client):
    assert (await client.get("/heroes")).json() == []

    async with aconnect_ws("/chat", client) as socket:
        await socket.send_text("hello")
        assert await socket.receive_text() == "wolf heard: hello"
```

- The async tests are run by the plugin of `anyio`, that `httpx` installs. They
  share the event loop of the application, and can use its services.
- **An application is only started once**: its registry is emptied when it is
  closed. Each test creates its own here, with a function.
- A start that fails is a `RuntimeError`. An error in a view is a 500, as with a
  server.
- A refused WebSocket is a `WebSocketDisconnect`, without its status.
- Without WebSockets, the `ASGITransport` of `httpx` is enough. It waits for the
  end of a response: a stream that doesn't end needs a real server.

## What is left out

What only exists for pages: `formats.HTML`, `@renderer`, the UI, the insertion of
resources, the static files and the `login_url` of the middlewares.

## What is missing

Only asyncio is supported, not trio.
