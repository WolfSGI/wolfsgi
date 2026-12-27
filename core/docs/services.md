# Services

A service is an object that a view needs and doesn't create: a SQL session, the
current user, a mailbox. It is registered once in the application, and
`request.get` gives it, by its class.

wolf uses [svcs](https://svcs.hynek.me/) for this: `application.services` is a
`svcs.Registry`, and each request has its own container.

```python
from webtest import TestApp
from wolfsgi.wsgi import Application, Response
from wolfsgi.core.resolvers.routing import RouteResolver


app = Application(resolver=RouteResolver())
client = TestApp(app)
route = app.resolver.router.register


class Settings(dict):
    pass


class Cart:

    def __init__(self, currency):
        self.currency = currency


def get_cart(svcs_container):
    return Cart(svcs_container.get(Settings)["currency"])


app.services.register_value(Settings, Settings(currency="EUR"))
app.services.register_factory(Cart, get_cart)


@route("/cart")
def show_cart(request):
    return Response.json(request.get(Cart).currency)


assert client.get("/cart").json == "EUR"
```

## Concepts

### Values and factories

- A **value** is shared by all the requests, and by all the threads: the
  settings, a client of an API, a pool of connections.
- A **factory** makes an object for each request that asks for it. It is called
  at the first `request.get`, and the same object is then returned until the
  end of the request. What is not asked for costs nothing.

A factory receives the container if its first argument is named
`svcs_container`. It can then ask for other services, `Request` included.

A class is only a key. To have two services of the same class, create a class
for each of them, or a `typing.NewType`.

### Services that have to be closed

A factory can be a context manager. What precedes the `yield` prepares the
service. What follows is run at the end of the request, once the view and the
middlewares have answered, but **before the response is sent**:

```python
from contextlib import contextmanager


class Connection:
    is_open = True


connections = []


@contextmanager
def connect():
    connection = Connection()
    connections.append(connection)
    try:
        yield connection
    finally:
        connection.is_open = False


app.services.register_factory(Connection, connect)


@route("/connected")
def connected(request):
    return Response.json(request.get(Connection).is_open)


assert client.get("/connected").json is True
assert connections[0].is_open is False
```

There is still time to answer with an error: if a service fails while it is
closed, the client receives a 500, and not the 200 of the view. An error raised
there means "the request failed". If it doesn't matter, the service has to
catch it.

### The closing phases

Some services do their work when they are closed: this is where a SQL session is
committed, or a mail sent. The order is then important. A mail that confirms an
order must not be sent if the order can't be saved.

This order can't be the one in which a view asked for the services. So each
factory declares its phase, with `@closing`:

| Phase                | For                                          | Examples |
|----------------------|----------------------------------------------|----------|
| `Phase.DEFAULT`      | the services that declare nothing. What can fail is done here, while everything can still be cancelled | storing a file |
| `Phase.COMMIT`       | making the data of the request permanent     | the SQL session of `wolfsgi.sql` |
| `Phase.AFTER_COMMIT` | what can't be undone, or only makes sense once the data is permanent | a mail, a job in a queue, a cache to clear |
| `Phase.RELEASE`      | what protects or serves the other phases     | a lock, a temporary folder |

Within a phase, the last one that was created is closed first: a service can
use those it asked for when it was created. Until
[a correction of svcs](https://github.com/hynek/svcs/pull/203) is released, there
is an exception: a generator that asks for them itself is closed after them. Ask
for them in a function that returns the context manager instead.

```python
from kettu.exceptions import HTTPError
from wolfsgi.core.container import Phase, closing


class Orders(list):
    pass


class Notifications(list):
    pass


journal = []


@closing(Phase.COMMIT)
@contextmanager
def save_orders():
    orders = Orders()
    yield orders
    # Not reached if the request has failed.
    journal.append(f"{len(orders)} saved")


@closing(Phase.AFTER_COMMIT)
@contextmanager
def send_notifications():
    notifications = Notifications()
    yield notifications
    journal.append(f"{len(notifications)} sent")


app.services.register_factory(Orders, save_orders)
app.services.register_factory(Notifications, send_notifications)


@route("/order/{quantity:digit}", methods=["POST"])
def order(request):
    # The order of these two lines doesn't matter.
    request.get(Orders).append("a book")
    request.get(Notifications).append("Thank you!")
    if request.route.params["quantity"] == "0":
        raise HTTPError(400, "Nothing to order.")
    return Response.redirect(request.application_uri)


client.post("/order/1", status=303)
assert journal == ["1 saved", "1 sent"]

journal.clear()
client.post("/order/0", status=400)
assert journal == []
```

### When the request has failed

A request fails when the view, a middleware or a service raises an error, a
`HTTPError` included. A returned response is an answer, whatever its status:
see [answering or refusing](../../wsgi/docs/response.md#answering-or-refusing).

The error is raised at the `yield` of the services, so that they can give up:

- **always**, for those of `COMMIT` and `AFTER_COMMIT`;
- **only if they ask for it** for the others, with
  `suppress_context_exit=False`. By default, svcs hides the error from them.

This flag is needed by a service of another phase that saves something. Without
it, the service would believe that everything went well, and keep the work of a
request that failed:

```python
class Uploads(list):
    pass


@contextmanager
def store_uploads():
    uploads = Uploads()
    yield uploads
    journal.append(f"{len(uploads)} stored")


app.services.register_factory(
    Uploads, store_uploads, suppress_context_exit=False)


@route("/upload", methods=["POST"])
def upload(request):
    request.get(Uploads).append("a file")
    raise HTTPError(400)


client.post("/upload", status=400)
assert journal == []
```

When a service fails while it is closed, those that remain are told in the same
way: a SQL commit that fails prevents the mails from being sent.

### What the phases can't do

The phases are only about the services. **What a middleware saves is saved
before all of them**: the HTTP session, and the transaction of the
`transaction` module with the ZODB. If a middleware fails, the SQL session is
not committed. The opposite is not true: a flash message can remain in the HTTP
session after a SQL commit that failed.

What a phase did can't be cancelled by the next ones either. If a mail can't be
sent, the client receives a 500 although the data is saved. When it matters,
save the message with the data, and send it later from a queue.

While it is closed, a service can only use those that are still open: the ones
of a later phase, and the ones of its own phase created before it. Nothing
checks it.

### Why phases, and not a transaction manager

Any service can take part in the end of the request, not only a SQL session: a
file, a job, a lock, a mail. It takes a `yield` and `@closing(...)`: no
interface to implement, and no other package.

A transaction manager goes further: with a commit in two steps, it asks each
participant whether it is ready, then tells all of them to commit. But this only
protects what can be prepared, then cancelled. A mail that was sent, or a call
to the API of a bank, can't be taken back. So they have a phase of their own,
`AFTER_COMMIT`, once the rest is saved.

In return, the phases guarantee an order, and that a failure stops what follows.
**They don't guarantee "all or nothing"**. If two services save in `COMMIT`, such
as two databases, and the second one fails, the first one is already saved:

```python
class Stock(list):
    pass


@closing(Phase.COMMIT)
@contextmanager
def save_stock():
    stock = Stock()
    yield stock
    raise ConnectionError("The database of the stock doesn't answer.")


app.services.register_factory(Stock, save_stock)


@route("/reserve", methods=["POST"])
def reserve(request):
    request.get(Stock).append("a book")
    # Created last, so saved first.
    request.get(Orders).append("a book")
    request.get(Notifications).append("Thank you!")
    return Response.redirect(request.application_uri)


client.post("/reserve", status=500)
# The order is saved. At least, the mail is not sent.
assert journal == ["1 saved"]
```

With a single database, this doesn't happen. For "all or nothing" between
several ones, use the `transaction` module, if each of them can take part in it.
A middleware commits its transaction, as in
[the ZODB example](../../examples/wsgi/zodb/middleware.py), and the services don't
commit anymore: `wolfsgi.sql` shows it
[with two databases](../../sql/README.md#two-databases-all-or-nothing). The mails
stay in `AFTER_COMMIT`: if this transaction can't be committed, the middleware
raises the error, and they are not sent.

### Streaming a response

A stream is read when the response is sent, so once the services are closed. It
can have its own services, by binding the request again:

```python
@route("/stream")
def stream(request):
    registry = request.services.registry

    def rows():
        with request.bind(registry):
            connection = request.get(Connection)
            for number in range(3):
                assert connection.is_open
                yield f"{number}\n".encode()

    return Response(200, rows(), {"Content-Type": "text/plain"})


assert client.get("/stream").text == "0\n1\n2\n"
assert not any(connection.is_open for connection in connections)
```

They are closed at the end of the stream, even if the client leaves before. But
the client has already received the "200 OK": an error can only interrupt the
response. What a middleware gave to the request, such as the HTTP session, is
not there: read it in the view.

### Services on demand

With `@ondemand`, a view receives its services by their annotations, instead of
asking for them:

```python
from wolfsgi.core.decorators import ondemand


class Discount:
    """No service is registered for this one."""


@route("/total")
@ondemand
def total(cart: Cart, settings: Settings, discount: Discount | None = None):
    return Response.json([cart.currency, dict(settings), discount])


assert client.get("/total").json == ["EUR", {"currency": "EUR"}, None]
```

Each parameter is, in this order:

1. the named argument that was given, such as the `context` of a view;
2. the service of its annotation. `User | None` stands for `User`;
3. its default value.

Without a default, a missing service is an error, even if the annotation accepts
`None`. The positional arguments are ignored: ask for the request with
`request: Request`. `@ondemand` is the closest decorator to the function, under
`@responds`.

It also works on a method, a class, and the elements of a page.

## Components

A component is something to install in an application. It registers its
services, connects itself to the events, or answers under a path:

```python
from wolfsgi.core.pluggability import Installable


class Clock:

    def __init__(self, timezone):
        self.timezone = timezone


class ClockService(Installable):

    def __init__(self, timezone="UTC"):
        self.timezone = timezone

    def install(self, application):
        application.services.register_factory(Clock, self.get_clock)

    def get_clock(self):
        return Clock(self.timezone)


app.use(ClockService("Europe/Paris"))


@route("/clock")
def clock(request):
    return Response.json(request.get(Clock).timezone)


assert client.get("/clock").json == "Europe/Paris"
```

`app.use` accepts several components, and calls their `install`, in order. This
is all that a reusable package needs.

### Several kinds of targets

`install_method` is for a component that can be installed on several kinds of
objects, each one in its own way. Don't override `install` then: it calls the
methods whose `_for` accepts the target.

This one counts the requests of an application, or of all those of a
`Mapping`:

```python
from wolfsgi.wsgi import Mapping
from wolfsgi.core.pluggability import install_method


class Counter(Installable):

    def __init__(self):
        self.requests = 0

    def count(self, application, request):
        self.requests += 1

    @install_method(_for=Application)
    def on_application(self, application):
        # The signals don't keep their receivers alive by default.
        application.events.lifecycle.on_request.connect(
            self.count, weak=False)

    @install_method(_for=Mapping)
    def on_mapping(self, mapping):
        for node in mapping.values():
            if isinstance(node, Application):
                self.on_application(node)


one, all_of_them = Counter(), Counter()
app.use(one)
all_of_them.install(Mapping({
    "/shop": app, "/blog": Application(resolver=RouteResolver())}))

client.get("/clock")
assert one.requests == all_of_them.requests == 1
```

`_for` is a class or a tuple of classes, and accepts their subclasses. All the
methods that accept the target are called, in the order of their names. If there
is none, a warning is logged. The documentation of
[`wolfsgi.core.pluggability`](../src/wolfsgi/core/pluggability.py) has a
longer example, which tells a load balancer whether a site works.

## The components of `wolfsgi.core`

### Mails: `PostOffice`

`PostOffice(path, create_message)` gives a `Mailman`. What is posted is written
in a `Maildir` in `Phase.AFTER_COMMIT`, unless the request has failed. Another
program sends the mails, such as
[postrider](https://pypi.org/project/postrider/).

`create_message` makes the messages. `wolfsgi.core` has none: postrider has one,
used here, or write yours, with the same arguments. `MessageFactory`, in the same
module as `PostOffice`, is its type.

```python
from pathlib import Path
from postrider import create_message
from wolfsgi.core.services.post import Mailman, PostOffice


app.use(PostOffice(Path("mails"), create_message))
Path("invoice.txt").write_text("42 EUR")


@route("/contact", methods=["POST"])
def contact(request):
    request.get(Mailman).post(
        "shop@example.com",
        ["ana@example.com"],
        "Your invoice",
        "Here it is.",
        html="<p>Here it is.</p>",
        files={"invoice.txt": Path("invoice.txt")},
    )
    return Response.redirect(request.application_uri)


client.post("/contact", status=303)
assert len(list(Path("mails/new").iterdir())) == 1
```

- `Mailman.post(origin, targets, subject, text, html=None, files=None)` gives
  its arguments to `create_message`, and returns the `email.message.Message`.
  `files` is a dict: a name, then a path or a binary file. The function of
  postrider reads the files immediately.
- `Mailman.append(message)` posts a message that is already made.
- `Mailman.remove(message)` gives up a message that was posted.

The messages are written at the end of the request. Until then, they can be
completed, with other headers for example:

```python
@route("/question", methods=["POST"])
def question(request):
    message = request.get(Mailman).post(
        "shop@example.com",
        ["support@example.com"],
        "A question",
        "Do you sell tea?",
    )
    message["Reply-To"] = "ana@example.com"
    return Response.redirect(request.application_uri)


client.post("/question", status=303)
assert any(
    "Reply-To: ana@example.com" in path.read_text()
    for path in Path("mails/new").iterdir())
```

### Translations: `TranslationService`

It chooses a language from the `Accept-Language` header, and gives:

- `Locale`: the language of the visitor, a string;
- `Translator`: its `translate` method, used by the templates too;
- `Translations`: all the catalogs.

```python
from vernacular import Translations
from wolfsgi.core.services.translation import Locale, TranslationService


app.use(TranslationService(
    translations=Translations(), accepted_languages=["fr", "en"]))


@route("/language")
def language(request):
    return Response.json(request.get(Locale))


def get_language(accepted):
    return client.get("/language", headers={"Accept-Language": accepted}).json


assert get_language("en, fr;q=0.5") == "en"
# None of them: the first one of the application.
assert get_language("de") == "fr"
```

- `TranslationService(*, translations, accepted_languages, default_domain="default")`:
  the languages of the application, the default one first.
- `TranslationService.from_paths(*, paths, accepted_languages, default_domain="default")`:
  the same, with the catalogs of some folders, in the layout of gettext:
  `{path}/{language}/LC_MESSAGES/{domain}.po`. The `.mo` files are used. Set
  `vernacular.COMPILE = True` before to make them.

To choose the language differently, from the profile of the user for example,
register your own factory for `Locale` after the component.

### Elsewhere

| Package | Gives |
|---------|-------|
| [wolfsgi.wsgi](../../wsgi/docs/components.md) | the templates, the users, the flash messages and the static files |
| [wolfsgi.asgi](../../asgi/README.md) | the users, for the async views |
| [wolfsgi.sql](../../sql/README.md) | a SQL session, with SQLModel, committed in `Phase.COMMIT` |
| [wolfsgi.form](../../form/README.md) | forms, with deform, and their CSRF token |
| [wolfsgi.jwt](../../jwt/README.md) | signed tokens |

## API

### `application.services`

A `svcs.Registry`. The two methods you need:

- `register_value(cls, value)`: the same object for all the requests.
- `register_factory(cls, factory, *, suppress_context_exit=True, ping=None)`: an
  object for each request. `ping` is a function that checks that the service
  works.

Registering a class again replaces its service.

wolf registers these ones. The `Base` classes are in `wolfsgi.core`: a
component that asks for them works on [an ASGI server](../../asgi/README.md) too.

| Class            | |
|------------------|---|
| `Application`, `BaseApplication` | the application |
| `URIResolver`    | its resolver |
| `Request`, `BaseRequest` | the request |
| `Query`, `Cookies`, `Data` | those of the request. Useful with `@ondemand` |
| `MatchedRoute`   | the route that was found. Missing until then |
| `Params`, `Extra`| `request.params` and `request.extra`, the variables of the path and the values for the requirements: see [the resolvers](resolvers.md#params-and-extra) |

### `RequestContainer`

`request.services`: the container of a request, a `svcs.Container`.

- `register_local_value(cls, value)`: give a service to this request only. This
  is what a middleware uses.
- `register_local_factory(cls, factory)`: the same, with a factory. The service
  is replaced even if it was already given.
- `registry`: the registry of the application.

### `wolfsgi.core.container`

- `closing(phase)`: declare the phase of a factory. It is the first decorator,
  above `@contextmanager`.
- `Phase`: `DEFAULT`, `COMMIT`, `AFTER_COMMIT` and `RELEASE`.

### `wolfsgi.core.decorators`

- `ondemand(func)`: call a function with the services it asks for.

### `wolfsgi.core.pluggability`

- `Installable`: the parent of the components. Override `install(application)`.
- `install_method(_for=...)`: a method that installs the component on a kind of
  target.
