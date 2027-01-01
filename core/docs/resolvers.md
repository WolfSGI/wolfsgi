# Resolvers

The resolver of an application finds the view of a request, and calls it. wolf
has three of them:

| Resolver | How it finds the view | Suits |
|----------|-----------------------|-------|
| [`RouteResolver`](#routeresolver) | by the path alone | most applications. It is the default: start with it |
| [`TrajectResolver`](#trajectresolver) | the path gives an object, made by a factory, then a view for its class | the objects of a SQL database |
| [`TraversingResolver`](#traversingresolver) | the path is followed from object to object, then a view for the class of the last one | a tree of objects, like the ZODB |

With the last two, the object that was found is the *context* of the view. What
depends on it, such as the permissions, the menu or the links, can be written
once for each class of object, instead of once for each URL.

With all of them, several views can share a URL: their
[requirements](#requirements) choose between them, on the request or on the
object.

## What they have in common

```python
from webtest import TestApp
from wolfsgi.wsgi import Application, Response
from wolfsgi.core.resolvers.routing import RouteResolver, Router


routes = Router()


@routes.register("/")
def index(request):
    return Response.html("<p>Hello</p>")


app = Application(resolver=RouteResolver(router=routes))
client = TestApp(app)
assert client.get("/").text == "<p>Hello</p>"
```

### Registering a view

The three resolvers register their views with the same arguments. Those of a
context come after its class: `views.register(Folder, "/edit", ...)`.

| Argument       | Default   | |
|----------------|-----------|---|
| `path`         | required  | with [variables](#the-paths) |
| `methods`      | `["GET"]` | a list of HTTP methods |
| `pipeline`     | `None`    | the [middlewares](../../wsgi/docs/middlewares.md#for-some-views-only) of this view |
| `name`         | `None`    | to make its URL |
| `requirements` | `None`    | the [conditions](#requirements) to use this view |
| `priority`     | `0`       | the highest one is tried first |

`register` gives back what it received, untouched: a view can be registered
several times, and called in a test like any function.

### What a view is

- **A function**, as above.
- **A class with a `__call__`**, for a view with some helpers.
- **An `APIView`**: a class whose methods have the name of the HTTP methods.
  Don't give `methods` then.

```python
from wolfsgi.core.resolvers import APIView


@routes.register("/notes", name="notes")
class Notes(APIView):

    def GET(self, request):
        return Response.json([])

    def POST(self, request):
        return Response.redirect(request.url_for("notes"))


client.get("/notes", status=200)
client.post("/notes", status=303)
```

**A class is instantiated once, when it is registered**, without arguments. The
instance is shared by all the requests: don't put anything about a request in
its attributes.

A view returns a `Response`. The [decorators of the rendering](../../wsgi/docs/rendering.md)
make it from a string or a dict.

### HTTP methods

A HEAD is answered by the view for GET, without the body, unless it has its
own. A method that nothing answers to is a 405, with the `Allow` header:

```python
answer = client.put("/notes", status=405)
assert answer.headers["Allow"] == "GET, HEAD, POST"
client.get("/unknown", status=404)
```

### The paths

They are those of [autorouting](https://pypi.org/project/autorouting/):

| Variable    | Accepts                          |
|-------------|----------------------------------|
| `{x}`       | anything but a slash             |
| `{x:digit}` | digits                           |
| `{x:alpha}` | letters from a to z              |
| `{x:alnum}` | letters, digits and underscores  |
| `{x:uuid}`  | a UUID                           |
| `{x:path}`  | anything, including slashes      |
| `{x:any}`   | the same, or nothing             |
| `{x:\d{4}}` | a regular expression, alone in its segment |

The most specific path is used, whatever the order of registration: `/user/me`
is preferred to `/user/{uid}`. The values are always strings, already decoded.

### `Params` and `Extra`

These are two dicts of the request, `request.params` and `request.extra`:

- `Params` has the variables of the path. `request.route.params` has them too.
  A step of a pipeline can add others.
- `Extra` has the values that the [requirements](#requirements) of the views and
  of the factories are checked against. It is empty until your application puts
  something in it.

They are services too: `request.get(Params)`, the annotation of an `@ondemand`
view and the factory of a service give the same dicts.

```python
from wolfsgi.core.decorators import ondemand
from wolfsgi.core.resolvers import Params


@routes.register("/archive/{year:digit}/{path:path}")
def archive(request):
    return Response.json(request.params)


@routes.register("/ondemand/{year:digit}")
@ondemand
def by_annotation(params: Params):
    return Response.json(params)


assert client.get("/archive/2026/a/b").json == {"year": "2026", "path": "a/b"}
assert client.get("/ondemand/2026").json == {"year": "2026"}
```

An application can have its own class. Its factory replaces the dict of the
request, that the resolver fills:

```python
from wolfsgi.core.request import BaseRequest


class ArchiveParams(Params):

    @property
    def year(self):
        return int(self["year"])


def archive_params(svcs_container):
    request = svcs_container.get(BaseRequest)
    request.params = ArchiveParams(request.params)
    return request.params


app.services.register_factory(Params, archive_params)


@routes.register("/next/{year:digit}")
@ondemand
def following(params: Params):
    return Response.json({"year": params.year + 1})


assert client.get("/next/2026").json == {"year": 2027}
```

### Requirements

Several views can share a path and a method. Their requirements choose between
them, on anything that is known about the request, or about the object that the
path leads to. Each view then does a single thing, without an `if` for the cases
of the others.

They are a dict. Its keys are `request`, for the request itself, and those of
`Extra`. Its values have a `matches(value)` method. A view is used if all of them
match. A key that is not in `Extra` doesn't match.

#### On the request

Here, the format that the client prefers:

```python
from dataclasses import dataclass
from kettu.exceptions import HTTPError


@dataclass(frozen=True)
class Produces:
    mimetype: str
    error = HTTPError(406)

    def matches(self, request):
        return request.headers.accept.negotiate([self.mimetype]) is not None


@routes.register("/report", requirements={"request": Produces("text/html")})
def html_report(request):
    return Response.html("<p>42</p>")


@routes.register(
    "/report", requirements={"request": Produces("application/json")})
def json_report(request):
    return Response.json(42)


def get_report(accept, **options):
    return client.get("/report", headers={"Accept": accept}, **options)


assert get_report("text/html").text == "<p>42</p>"
assert get_report("application/json").json == 42
get_report("image/png", status=406)
```

If no view matches, this is a 404, unless the requirement has an `error`: it
tells what its refusal means.

#### On a value of `Extra`

A middleware of the application runs before the view is chosen. What it puts in
`Extra` is found once, for all the views. Here, some visitors try the next
version of a page:

```python
@dataclass(frozen=True)
class Is:
    expected: object

    def matches(self, value):
        return value == self.expected


def version(handler):
    def middleware(request):
        cookies = request.cookies or {}
        request.extra["version"] = cookies.get("version")
        return handler(request)
    return middleware


shop = Application(resolver=RouteResolver(), middlewares=(version,))


@shop.resolver.router.register("/")
def shop_index(request):
    return Response.html("<p>The shop</p>")


@shop.resolver.router.register("/", requirements={"version": Is("next")})
def next_index(request):
    return Response.html("<p>The new shop</p>")


client = TestApp(shop)
assert client.get("/").text == "<p>The shop</p>"
client.set_cookie("version", "next")
assert client.get("/").text == "<p>The new shop</p>"

client = TestApp(app)
```

The view without requirements is for all the other cases.

#### On the object

With `TrajectResolver` and `TraversingResolver`, the view is chosen once the
object is there. What found it can put something about it in `Extra`: a factory,
or a consumer. The same URL then has a view for each state of the object: see
[A view for a state of the object](#a-view-for-a-state-of-the-object).

The [factories](#the-factories) of `TrajectResolver` have requirements too: a
factory is chosen with what the middlewares and the previous factories put in
`Extra`.

| `Extra` can be filled by... | `RouteResolver` | `TrajectResolver` | `TraversingResolver` |
|-----------------------------|-----------------|-------------------|----------------------|
| a middleware of the application | yes | yes | yes |
| the factories, all along the path | | yes | |
| the consumers, all along the path | | | yes |

This is the same with `wolfsgi.asgi`. The `pipeline` of a view comes too late:
the view is already chosen.

#### Writing a requirement

Any object with a `matches(value)` method is one. Some are already written:

- `Wildcard`, in `autorouting.matchers`, for a text: `Wildcard("invoice-*")`;
- the matchers of [PyHamcrest](https://pypi.org/project/PyHamcrest/), as they
  are:

```py
from hamcrest import greater_than, has_entries

requirements={"pages": greater_than(100)}
requirements={"customer": has_entries(country="BE")}
```

#### With simple functions

`When`, of [prejudice](https://pypi.org/project/prejudice/), makes a requirement
of some functions, that receive the request and tell whether they accept it. They
all have to:

```python
from prejudice import HTTPConstraintError, When


@dataclass(frozen=True)
class enabled:
    name: str

    def __call__(self, request):
        return self.name in request.query.getlist("enabled")


def is_french(request):
    return request.query.get("lang") == "fr"


beta = When(
    enabled("beta"), is_french,
    error=HTTPConstraintError("Only for the testers.", status=403))


@routes.register("/beta", requirements={"request": beta})
def show_beta(request):
    return Response.html("<p>Bonjour</p>")


client.get("/beta?enabled=beta&lang=fr", status=200)
refused = client.get("/beta?enabled=beta", status=403)
assert refused.text == "Only for the testers."
```

- **A condition with a parameter is a frozen dataclass**, like `enabled`: two
  `enabled("beta")` are then equal, and two identical routes are refused, as
  told below. A function made by another one is never equal to the next.
- **The `error` tells what a refusal means**, once no view of the path matches.
  It is a `HTTPConstraintError`, with a status, a message and some `headers` if
  needed. Without it, this is a 404.
- It is also a condition for a slot or an action: `conditions=(beta,)`. The
  link and its view then have the same rule. A refusal hides them, whatever
  the `error`.
- **It can ask for services**, with [`@ondemand`](services.md#services-on-demand).
  They are only created if the condition is checked:

  ```py
  @ondemand
  def is_owner(user: User):
      return user is not None and not user.couser


  cousers = When(enabled("cousers"), is_owner)
  ```

  Without authentication, there is no `User` service: this is an error. With it,
  an anonymous user is `None`.
- It is not `async`: with `wolfsgi.asgi`, it can't wait for a service. An
  `async def` function is refused with a `TypeError`.
- What depends on the object belongs to the `pipeline` of the view, or to
  `Extra`.

The other views of the path are tried first. With another one for some visitors,
the 403 is only for those that both refuse:

```python
def is_tester(request):
    return request.query.get("tester") == "yes"


@routes.register("/beta", requirements={"request": When(is_tester)})
def test_beta(request):
    return Response.html("<p>Test</p>")


assert client.get("/beta?enabled=beta&lang=fr").text == "<p>Bonjour</p>"
assert client.get("/beta?tester=yes").text == "<p>Test</p>"
client.get("/beta", status=403)
```

#### Which view is used

The views of a path are tried by priority, then from the one with the most
requirements to the one with the fewest. When two of them can match the same
request with as many requirements, give a `priority` to one. Otherwise, the first
registered is used.

- **Two views that have the same requirements and the same priority are refused**
  with a `ValueError`: the second one would never be used. The requirements are
  compared with `==`: this is why those above are dataclasses. Two matchers of
  PyHamcrest are never equal, so this mistake is not seen with them.
- **The path is chosen first.** If the views of `/user/me` all refuse a request,
  those of `/user/{uid}` are not tried.
- **They share their name**, since they share their URL: `url_for` doesn't need
  to know which one will answer.

### The URL of a view

Give a name to a view, and never write its URL anywhere else. With any
resolver, `request.url_for` returns the absolute URL, and `resolver.path_for`
the path inside the application. Their arguments depend on the resolver. The
variables are checked and encoded, and those that are not in the path go to the
query.

A missing variable is a `KeyError`, and a wrong one a `ValueError`.

### Merging

A module can have its own registry, and the application merges them with `|`,
or `|=` for its own:

```python
others = Router()


@others.register("/contact", name="contact")
def contact(request):
    return Response.html("<p>Contact</p>")


app.resolver.router |= others
client.get("/contact")
```

Whole resolvers can be merged too.

- A name belongs to a single path: the same name for two paths is a `NameError`.
- Two views for the same path and the same method need different requirements or
  different priorities. Otherwise, the second one would never be used: this is a
  `ValueError`, when it is registered as well as when it is merged.

## `RouteResolver`

The path is enough to find the view, which is called with the request alone.
All the above is about it. `Router` has the routes: it is
`app.resolver.router`.

The URL of a view is `request.url_for(name, **variables)`:

```python
@app.resolver.router.register("/tag/{name}", name="tag")
def tag(request):
    return Response.json(request.url_for("tag", name="a b", page=2))


assert client.get("/tag/any").json == "http://localhost/tag/a%20b?page=2"
```

A view that needs an object loads it by itself. When several views need the
same one, a step of their pipeline can load it, and give it as their context:
see `with_folder` in the
[routing example](../../examples/wsgi/routing/folder.py).

## `TrajectResolver`

The path is read in two steps. *Factories* make the object from the beginning
of the path, then a *view* of the class of this object is found with what
remains:

```
/folders/1/documents/a/edit
└────────┘                    Application → Folder
          └──────────┘        Folder      → Document
                      └───┘   the view of Document
```

```python
from wolfsgi.core.resolvers.traject import (
    ContextRegistry, TrajectResolver, ViewRegistry)


class Folder:

    def __init__(self, uid, documents):
        self.uid = uid
        self.documents = documents


class Document:

    def __init__(self, uid, text):
        self.uid = uid
        self.text = text


FOLDERS = {"1": Folder("1", {"a": Document("a", "Some text")})}

contexts = ContextRegistry()
views = ViewRegistry()


@contexts.register(Application, "/folders/{folder_id}")
def get_folder(request, root, *, folder_id) -> Folder:
    return FOLDERS.get(folder_id)


@contexts.register(Folder, "/documents/{document_id}")
def get_document(request, folder, *, document_id) -> Document:
    return folder.documents.get(document_id)


@views.register(Application, "/", name="view")
def home(request, *, context):
    return Response.html("<p>Welcome</p>")


@views.register(Folder, "/", name="view")
def view_folder(request, *, context):
    return Response.json([
        request.url_for(context, "view", target=document, document_id=uid)
        for uid, document in context.documents.items()])


@views.register(Document, "/", name="view")
def view_document(request, *, context):
    return Response.json(context.text)


@views.register(Document, "/edit", name="edit")
def edit_document(request, *, context):
    return Response.json(request.url_for(context, "edit"))


library = Application(
    resolver=TrajectResolver(contexts=contexts, views=views))
client = TestApp(library)

client.get("/")
assert client.get("/folders/1").json == [
    "http://localhost/folders/1/documents/a"]
assert client.get("/folders/1/documents/a").json == "Some text"
assert client.get("/folders/1/documents/a/edit").json == (
    "http://localhost/folders/1/documents/a/edit")
```

### The factories

A factory is registered for the class it starts from. The root is the
`Application`. It receives the request, the parent, and the variables of its
path by name.

- **Its return annotation is required**: this is how the URLs are found back. If
  it returns objects of several classes, announce them all:
  `-> Folder | Document`. The annotations of a factory are evaluated when it is
  registered, even with `from __future__ import annotations`: a name that is
  only imported under `TYPE_CHECKING` is a `NameError`.
- Without an object, it returns `None`: this is a 404. It can also raise a
  `HTTPError`.
- It can be `async def` with the `TrajectResolver` of
  [wolfsgi.asgi](../../asgi/README.md#the-objects-of-a-path) only.

```python
client.get("/folders/2", status=404)
client.get("/folders/1/documents/b", status=404)
```

The longest path is tried first. A factory is only used if what it accepts is
at the beginning of the path. This search is the one of
[trailway](https://pypi.org/project/trailway/), which can be used without wolf.

The factories have [requirements](#requirements) too, which choose between them
as between the views. They receive the request, and what the middlewares and the previous
factories put in `Extra`. Here, a client can ask for the folder as it was:

```python
class OldFolder(Folder):
    pass


@dataclass(frozen=True)
class HasHeader:
    name: str

    def matches(self, request):
        return request.headers.get(self.name) is not None


@contexts.register(
    Application, "/folders/{folder_id}",
    requirements={"request": HasHeader("Accept-Datetime")})
def get_old_folder(request, root, *, folder_id) -> OldFolder:
    return OldFolder(folder_id, {})


date = "Thu, 01 Jan 2026 00:00:00 GMT"
assert client.get("/folders/1", headers={"Accept-Datetime": date}).json == []
```

When all the factories of a path refuse the request, a shorter path is tried,
then the views. If nothing answers, this is a 404: the `error` of a requirement
is only for the views. A factory that means something else raises a `HTTPError`.

### A factory for several classes

As for the views, a class has the factories of its parents. A factory that is
registered for a base class is thus used at every level, without being written
again:

```python
class Commentable:
    pass


class Album(Commentable):
    pass


class Photo(Commentable):
    pass


class Comment:
    pass


gallery = Application(resolver=TrajectResolver())
contexts = gallery.resolver.contexts


@contexts.register(Application, "/albums/{album_id}")
def get_album(request, root, *, album_id) -> Album:
    return Album()


@contexts.register(Album, "/photos/{photo_id}")
def get_photo(request, album, *, photo_id) -> Photo:
    return Photo()


@contexts.register(Commentable, "/comments/{comment_id}")
def get_comment(request, parent, *, comment_id) -> Comment:
    return Comment()


@gallery.resolver.views.register(Commentable, "/", name="view")
def view_commentable(request, *, context):
    return Response.json(request.url_for(
        context, "view", target=Comment(), comment_id="9"))


@gallery.resolver.views.register(Comment, "/", name="view")
def view_comment(request, *, context):
    return Response.json(context.__parent__.__class__.__name__)


client = TestApp(gallery)
assert client.get("/albums/1").json == (
    "http://localhost/albums/1/comments/9")
assert client.get("/albums/1/photos/2").json == (
    "http://localhost/albums/1/photos/2/comments/9")
assert client.get("/albums/1/comments/9").json == "Album"
assert client.get("/albums/1/photos/2/comments/9").json == "Photo"
```

### The views of a class

A view is called with the request, and with the `context` by name. It is looked
for with the class of the context, then with its parents: a view of `object` is
a view of everything. A more specific class has the last word.

```python
@views.register(object, "/class", name="class")
def show_class(request, *, context):
    return Response.json(context.__class__.__name__)


client = TestApp(library)
assert client.get("/class").json == "Application"
assert client.get("/folders/1/class").json == "Folder"
```

### A view for a state of the object

The class of the context is not always enough: a draft is edited, and a paid
invoice is only read. A factory knows the object. It puts what matters in
[`Extra`](#params-and-extra), and the [requirements](#requirements) of the views
do the rest:

```python
@dataclass
class Invoice:
    status: str


@dataclass(frozen=True)
class Status:
    expected: str
    error = HTTPError(409, "The status of this invoice doesn't allow it.")

    def matches(self, status):
        return status == self.expected


INVOICES = {"1": Invoice("draft"), "2": Invoice("paid")}

billing = Application(resolver=TrajectResolver())
invoice_views = billing.resolver.views


@billing.resolver.contexts.register(Application, "/invoices/{invoice_id}")
def get_invoice(request, root, *, invoice_id) -> Invoice | None:
    invoice = INVOICES.get(invoice_id)
    if invoice is not None:
        request.extra["status"] = invoice.status
    return invoice


@invoice_views.register(
    Invoice, "/", name="view", requirements={"status": Status("draft")})
def view_draft(request, *, context):
    return Response.html("<p>To be completed</p>")


@invoice_views.register(
    Invoice, "/", name="view", requirements={"status": Status("paid")})
def view_paid(request, *, context):
    return Response.html("<p>Paid, thank you</p>")


@invoice_views.register(
    Invoice, "/", methods=["DELETE"], requirements={"status": Status("draft")})
def delete_draft(request, *, context):
    return Response(204)


client = TestApp(billing)
assert client.get("/invoices/1").text == "<p>To be completed</p>"
assert client.get("/invoices/2").text == "<p>Paid, thank you</p>"
client.delete("/invoices/1", status=204)
client.delete("/invoices/2", status=409)
```

- Neither view checks the status, and the 409 is written once.
- A new status is a new view, in any module: the others don't change.
- If the views of a class all refuse the request, those of its parents are tried.
  A view of a base class can thus be the one for all the other cases.

The [traject example](../../examples/wsgi/traject/views.py) chooses the page of a
document from its type, which is a column in the database.

With `TraversingResolver`, a consumer does the same: it receives the request too.

### The URLs

`request.url_for(source, name, target=None, parent=None, **variables)`:

| To have the URL of... | |
|-----------------------|---|
| a view of the context | `url_for(context, "edit")` |
| an object below the context | `url_for(context, "view", target=document, document_id="a")` |
| any object, from the root | `url_for(app, "view", target=document, folder_id="1", document_id="a")` |
| another object of the same class, next to the context | `url_for(context, "view", target=other, document_id="b")` |
| an object inside another one | `url_for(context, "view", target=document, parent=folder, document_id="a")` |

The variables are those of the contexts, from the source to the target, then
those of the view. Only the class of the target matters: an object that was not
in the path of the request knows nothing about where it is.

```python
path_for = library.resolver.path_for

assert path_for(
    library, "view", target=Document("b", ""), folder_id="1", document_id="b"
) == "/folders/1/documents/b"
```

The URL is found by following the factories, from the class of the source to the
class of the target. When several ways lead to it, the one with the fewest
factories is used. From the root, a comment of the gallery is thus the one of an
album: only `parent` tells that it is in a photo.

A factory that announces a base class leads to the objects of its subclasses,
but not to what is below them: their own factories are not known from the base
class. Announce these subclasses instead.

## `TraversingResolver`

The objects already know what they contain. The path is followed from one to the
next, starting from the `PublicationRoot`, a service that you register:

```python
from wolfsgi.core.resolvers.traversing import (
    PublicationRoot, TraversingResolver)


class Section(dict):
    """It contains other sections, and pages."""


class Page:

    def __init__(self, text):
        self.text = text


root = Section(news=Section(first=Page("Hello")))

wiki = Application(resolver=TraversingResolver())
wiki.services.register_value(PublicationRoot, root)


@wiki.resolver.views.register(Section, "/", name="view")
def view_section(request, *, context):
    return Response.json(sorted(context))


@wiki.resolver.views.register(Page, "/", name="view")
def view_page(request, *, context):
    return Response.json([context.text, request.url_for(context, "view")])


client = TestApp(wiki)
assert client.get("/").json == ["news"]
assert client.get("/news").json == ["first"]
assert client.get("/news/first").json == [
    "Hello", "http://localhost/news/first"]
client.get("/news/unknown", status=404)
```

There is no factory, and no depth to declare. When a name leads to nothing, what
remains of the path is for the views, which are the same as those of
[`TrajectResolver`](#the-views-of-a-class). An object that has the name of a view
thus hides this view.

With a database, `PublicationRoot` is registered with a factory, which asks for
the connection: see the
[zodb example](../../examples/wsgi/zodb).

### Consumers

A *consumer* tells how to go from an object to the next one. It is registered
for a class, and this is what makes traversing powerful: each kind of object is
free to understand the path in its own way.

By default, there is a single one, for all the objects: `ItemConsumer`, which
looks for `obj[name]`. A blog can add its own for its posts, found by year, and
leave the rest as it is:

```python
from wolfsgi.core.resolvers.consumers import (
    NOT_FOUND, BaseConsumer, ConsumerRegistry, base_consumers)
from wolfsgi.core.resolvers.traversing import Publisher


class Blog:

    def __init__(self, posts):
        self.posts = posts


class Year(dict):
    pass


blog_consumers = ConsumerRegistry()


@blog_consumers.register((Blog,), order=1)
class YearConsumer(BaseConsumer):

    def resolve(self, obj, name, request):
        if name not in obj.posts:
            return NOT_FOUND
        return Year(obj.posts[name])


root["blog"] = Blog({"2026": {"wolf": Page("A framework")}})
wiki.resolver.publisher = Publisher(base_consumers | blog_consumers)
assert client.get("/blog/2026/wolf").json == [
    "A framework", "http://localhost/blog/2026/wolf"]
```

- `resolve(obj, name, request)` returns the next object, or `NOT_FOUND`. The
  next consumer is then tried.
- `self.context` is the object it was created for: the same as `obj`.
- The consumers of an object are tried by `order`. The default one has `999`.
- To consume several names at once, override
  `__call__(request, obj, stack)`. It returns whether something was found, the
  object, and what remains of the stack, a `deque` of names.

Registering in `base_consumers` itself works too, for all the applications of
the process.

### The URLs

The URL of a view is `request.url_for(context, name, **variables)`.

The context of a view knows its path. **Another object doesn't**: the consumers
can find it by any name. A view that knows where it is says it with `Located`:

```python
from wolfsgi.core.resolvers import Located


@wiki.resolver.views.register(Section, "/links", name="links")
def links(request, *, context):
    children = (
        Located(child, parent=context, path=f"/{name}", id=name)
        for name, child in context.items())
    return Response.json([
        request.url_for(child, "view") for child in children])


assert client.get("/news/links").json == ["http://localhost/news/first"]
```

An object that is not located is taken for the root.

## `Located`

With the last two resolvers, the context is a `Located`: a transparent proxy of
the object, which adds where it was found. The object is not modified: it may be
shared, or persistent.

| Attribute     | |
|---------------|---|
| `__parent__`  | the previous object of the path, located too, or the root |
| `__path__`    | the path from the root, decoded |
| `__id__`      | its name, with traversing. `None` with traject |
| `__wrapped__` | the object itself |

It behaves like the object: `isinstance` and `context.__class__` give its class.
Only `type(context)` and `is` tell the difference. Use `context.__wrapped__` if
a library needs the object itself.

## Writing a resolver

A resolver has a `resolve(request)` method, which returns the response. With a
`path_for`, `request.url_for` works too:

```python
from wolfsgi.core.resolvers import URIResolver


class SinglePage(URIResolver):

    def __init__(self, view):
        self.view = view

    def resolve(self, request):
        return self.view(request)

    def path_for(self, path="/"):
        return path


single = TestApp(Application(resolver=SinglePage(
    lambda request: Response.json(request.url_for("/any")))))
assert single.get("/some/path").json == "http://localhost/any"
```

## API

### `wolfsgi.core.resolvers`

- `URIResolver`: the contract of a resolver.
- `APIView`: the parent of the views with a method for each HTTP method.
- `Located(wrapped, *, parent, path, id=None)`: an object, and where it is. If
  the parent is located, its path comes before.
- `Params`, `Extra`: the two dicts described above.

### `wolfsgi.core.resolvers.routing`

- `RouteResolver(*, router=...)`: an `Application` has one by default.
- `RouteResolver.path_for(name, **variables)`: the path, or `None` if the name
  is unknown. `request.url_for` then raises a `LookupError`.
- `Router`: the routes. `register(path, methods=None, pipeline=None, name=None, requirements=None, priority=0)`
  is a decorator.

### `wolfsgi.core.resolvers.traject`

- `TrajectResolver(*, contexts=..., views=...)`
- `TrajectResolver.path_for(source, name, target=None, parent=None, **variables)`:
  a `LookupError` is raised if there is no such view, or nothing that leads to
  the target.
- `ContextRegistry`: the factories. `register(root, path, ...)` is a decorator.
  It is a `Trail` of [trailway](https://pypi.org/project/trailway/), whose
  factories receive the request. They are used for all the methods of HTTP.
- `ViewRegistry`: the views, by class. `register(cls, path, ...)` is a
  decorator. It is also the one of `TraversingResolver`.
- `ViewRegistry.call(request, context, path)`: find the view of a context, and
  answer with it. Useful in a resolver of your own.
- The `NotFound` of trailway: there is no object for a path. The resolver turns
  it into a 404.

### `wolfsgi.core.resolvers.traversing`

- `TraversingResolver(*, publisher=..., views=...)`
- `TraversingResolver.path_for(context, name, **variables)`: a `LookupError` is
  raised if there is no such view.
- `Publisher(consumers=base_consumers)`: follows the path.
- `PublicationRoot`: the class under which the root is registered. The root
  doesn't have to inherit from it.

### `wolfsgi.core.resolvers.consumers`

- `BaseConsumer`: write `resolve(obj, name, request)`.
- `ConsumerRegistry`: `register((cls,), order=...)` is a decorator.
- `base_consumers`: the default registry, with `ItemConsumer`.
- `NOT_FOUND`: what a consumer returns when it finds nothing.
