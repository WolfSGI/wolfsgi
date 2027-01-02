# Rendering

A view can return a string or a dict, and let a decorator make the `Response`.
Nothing here is required: `Response.html` and `Response.json` are enough for a
small application.

```python
from pathlib import Path
from webtest import TestApp
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.rendering import formats, renderer, responds


app = Application()
client = TestApp(app)
route = app.resolver.router.register


@route("/hello")
@responds(formats.HTML)
def hello(request):
    return "<p>Hello</p>"


@route("/data")
@responds(formats.JSON)
def data(request):
    return {"answer": 42}


assert client.get("/hello").content_type == "text/html"
assert client.get("/data").json == {"answer": 42}
```

## Concepts

### Two decorators

`@responds` makes the `Response`, in a format. `@renderer` fills a template from a
dict, or puts a string in a layout: it gives **a string**, and is put under
`@responds(formats.HTML)`.

| Decorator                 | The view returns | It gives |
|---------------------------|------------------|----------|
| `@responds(formats.HTML)` | a string         | a `Response`, with the [resources](#the-resources-of-a-page) of the page |
| `@responds(formats.JSON)` | a dict or a list | a `Response` |
| `@renderer`               | a dict, for a template, or a string | a string |

They leave a `Response` untouched: a view can return a redirection instead of
its content.

Their order, from the top: `register`, `@responds`, `@renderer`, `@ondemand`,
then the view.

**[The formats](../../core/docs/formats.md) have their own page**: the status, the
CSV, the streams, using a format without a request, writing yours. All of it is
true for `formats.HTML` too. This page is about what a site adds: the templates
and the resources.

### `UI`

The templates, the layouts and the slots of a site are gathered in a `UI`, a
component to install. It is a service too: `request.get(UI)`.

```python
from wolfsgi.wsgi.rendering.templates import Templates
from wolfsgi.wsgi.rendering.ui import UI


def write(name, content):
    """The templates are files: this page writes its own."""
    path = Path("templates", name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


write("page.pt", "<h1>${title}</h1>")

ui = UI(templates=Templates(Path("templates").resolve()))
app.use(ui)
```

Several can be merged with `|`: a package can come with its own, and the
application keeps the last word, by being on the right.

### Templates

They are [Chameleon](https://chameleon.readthedocs.io/) templates, run by
`chameleon_rs`. `Templates` finds those of a folder: `views/index.pt` is named
`views/index`. The suffixes are `.pt` and `.cpt`, and `.txt` for a plain text.

```python
@route("/page")
@responds(formats.HTML)
@renderer(template="page", layout_name=None)
def page(request):
    return {"title": "<Hello>"}


assert client.get("/page").text == "<h1>&lt;Hello&gt;</h1>"
```

**`${title}` is escaped.** `${structure: title}` and
`tal:content="structure title"` are not: only use them for some HTML that you
made.

The view gives its own names, and a template always has these ones:

| Name      | |
|-----------|---|
| `request` | the request |
| `view`    | the view of the page: the function, or the instance of the class |
| `context` | the context of the page, with the resolvers that have one |
| `ui`      | the `UI`, or `None` |
| `macros`  | the templates of `UI(macros=...)` |

If the view returns one of these names, it is used instead.

A relative path given to `Templates` starts from the module that creates it, not
from the current folder.

### Layouts

A layout is what surrounds the content of the pages: the head, the menu, the
footer. `@renderer` puts the content in the layout named `""`, unless the view
asks for another one, or for none with `layout_name=None`.

```python
write("layout.pt", """<html>
  <head><title>Shop</title></head>
  <body>
    <nav tal:content="structure slot:menu" />
    <main tal:content="structure content" />
  </body>
</html>""")
ui.templates |= Templates(Path("templates").resolve())


@ui.layouts.register(..., name="")
@renderer(template="layout", layout_name=None)
def layout(request, view, context, name, content):
    return {"content": content}


@route("/", name="home")
@responds(formats.HTML)
@renderer
def home(request):
    return "<p>Welcome</p>"


answer = client.get("/")
assert "<title>Shop</title>" in answer
assert "<main><p>Welcome</p></main>" in answer
```

A layout is a function that returns a string. It receives the request, then
`view`, `context`, `name` and `content` by name: its parameters must have these
names. It is not required to have a template.

The first argument of `register` tells for which pages it is made:

- `...`: all of them;
- `{"view": Login}`: those of a class of view;
- `{"context": Folder}`: those of a class of object;
- `{"request": MobileRequest}`: those of a class of request.

They can be combined. The most specific one is used: the request is compared
first, then the view, then the context. This is
[signature_registries](https://pypi.org/project/signature_registries/).

### Slots

A slot is a place in a template, to be filled by any module of the application:
a menu, some messages, a sidebar. The template only knows its name:
`structure slot:menu`.

It is made of two parts:

- a **slot**, also called its *manager*: it receives the items and arranges
  them;
- its **items**, or *subslots*. Each one is registered separately.

```python
from html import escape
from authsources.identity import User
from prejudice.errors import ConstraintError


@ui.slots.register(..., name="menu")
class Menu:

    def __call__(self, request, *, view, context, items):
        return "".join(
            item(request, manager=self, view=view, context=context)
            for item in items)


@ui.subslots.register({"manager": Menu}, name="home")
def home_item(request, manager, view, context):
    return f'<a href="{escape(request.url_for("home"))}">Home</a>'


def is_known(request, **kwargs):
    if request.get(User, default=None) is None:
        raise ConstraintError("Only for the users.")


@ui.subslots.register(
    {"manager": Menu}, name="logout", conditions=(is_known,))
def logout_item(request, manager, view, context):
    return "<a>Logout</a>"


assert '<nav><a href="http://localhost/">Home</a></nav>' in client.get("/")
```

- The slot and its items are registered like a layout. The items have one more
  type, `manager`, which tells which slot they are for.
- A slot is a class, as here, or a function. With a function, there is no class
  to tell its items apart: they are given to all the slots.
- `conditions` hide a slot or an item: a function that raises a
  `ConstraintError`. **This doesn't protect the page behind a link**: it needs
  its own [permission](middlewares.md#for-some-views-only).
- An item with the same name replaces the one of a more general type. The items
  are in the order of their registration.
- A slot that doesn't exist for a page shows nothing.
- They can have a template, with `@renderer(template=..., layout_name=None)`.
  `view` and `context` are then those of the page.

### The resources of a page

The styles and the scripts are declared with
[html_resources](https://pypi.org/project/html_resources/), with their
dependencies. `formats.HTML` adds their tags to the page, in the right order:

- those of `UI(resources=[...])` are on all the pages made by `formats.HTML`;
- those of `@responds(formats.HTML, resources=[...])` are for this view;
- any function called during the request can ask for its own, with
  `request.get(BoundResources).add(resource)`.

A [`ResourceManager`](components.md#static-files-resourcemanager) is needed: it
serves the files, and knows their URL. Without one, a warning is logged and
nothing is added. A resource that is not in its repository is not added either, with a
warning that gives its path: its library was probably forgotten. This path starts with
the name of the library, without a slash before it: `shop/chart.js`.

A file that something else serves, like a CDN or the web server, needs a `root`:
`JSResource("shop/chart.js", root="/assets")`.

```python
from html_resources.library import Library
from html_resources.store import Repository
from wolfsgi.wsgi.resources import ResourceManager


static = Path("static").resolve()
static.mkdir()
(static / "chart.js").write_text("draw();")

library = Library.from_discovery("shop", static)
chart = library.bind("chart.js", bottom=True)

repository = Repository()
repository.add(library)
app.use(ResourceManager(repository, "/static"))


@route("/chart")
@responds(formats.HTML, resources=[chart])
@renderer
def show_chart(request):
    return "<p>Here is a chart</p>"


answer = client.get("/chart")
assert 'src="http://localhost/static/shop/chart.js"' in answer
assert "chart.js" not in client.get("/")
```

The tags are put before `</head>`, or before the last `</body>` for those
declared with `bottom=True`. A page without these tags, like a fragment, doesn't
receive them.

The tags are made once for the same resources and the same host, then kept. Those of a
page with an inline resource are made each time, as its code can be that of a single
request.

For any other file of a library, like an image or an icon, `ui.resource_url` gives the
URL to a template:

```python
(static / "logo.svg").write_text("<svg></svg>")
library.add("logo.svg")
repository.add(library)

write("brand.pt", """
<img src="${ui.resource_url(request, 'shop/logo.svg')}" />
""")
ui.templates |= Templates(Path("templates").resolve())


@route("/brand")
@responds(formats.HTML)
@renderer(template="brand")
def brand(request):
    return {}


assert 'src="http://localhost/static/shop/logo.svg"' in client.get("/brand")
```

Unlike a path written by hand, it remains right under another path, or if the
application is mounted somewhere else. An unknown file is a `LookupError`.

### A view in a larger page

A page can display a view that is written as if it were alone: a form in a slot, or the
pages of [`wolfsgi.composed`](../../composed/README.md). `embed` tells this view where
it is, and the view reads it with the service `Embedded`:

- `url`: what leads to the view, which is not always the URL of the page;
- `id`: its own in the whole page, to make the ids of its HTML.

```python
from wolfsgi.wsgi.rendering.embedded import Embedded, embed


@route("/search")
@responds(formats.HTML)
def search(request):
    embedded = request.get(Embedded, default=None)
    url, id = embedded or ("/search", "search")
    return f'<form id="{id}" action="{url}"><input name="text"></form>'


@ui.subslots.register({"manager": Menu}, name="search")
def search_item(request, manager, view, context):
    with embed(request, "/search", "menu-search"):
        return responds.raw(search, request)


assert '<form id="menu-search" action="/search">' in client.get("/")
assert '<form id="search" action="/search">' in client.get("/search")
```

`responds.raw` gives what the view returns, without making a `Response`. If its
`@renderer` has a layout, add `layout_name=None`.

`Embedded` is missing, or `None`, for a view that is alone in its page. An `embed`
inside another one adds the two ids: `outer__inner`. The forms of
[`wolfsgi.form`](../../form/README.md#a-form-in-a-slot) read it by themselves.

### A view that only lives in a slot

A form in a sidebar often has no page of its own: it is sent, and its errors are
displayed, in the page where it is. Such a slot has an address, `/page/@@slot:name`, and
so does an item, `/page/@@slot:manager/item`. There is nothing to declare but the `UI`.
`show_view` displays the view and gives it this address:

```python
from wolfsgi.core.resolvers import APIView
from wolfsgi.wsgi.rendering.embedded import show_view


class Newsletter(APIView):

    @responds(formats.HTML)
    @renderer
    def GET(self, request):
        url, id = request.get(Embedded)
        return (f'<form id="{id}" action="{url}" method="post">'
                '<input name="mail"></form>')

    @responds(formats.HTML)
    @renderer
    def POST(self, request):
        if not dict(request.data.form or ()).get("mail"):
            return "<p>An address is required.</p>"
        return Response.redirect(request.url_for("home"))


newsletter = Newsletter()


@ui.subslots.register({"manager": Menu}, name="newsletter")
def newsletter_item(request, manager, view, context):
    return show_view(request, newsletter)


answer = client.get("/")
assert 'action="/@@slot:menu/newsletter"' in answer

answer = client.post("/@@slot:menu/newsletter", {"mail": ""})
assert "An address is required." in answer
assert "<p>Welcome</p>" in answer
client.post("/@@slot:menu/newsletter", {"mail": "ana@example.com"}, status=303)
```

**The page is displayed with its `GET`**, whatever was sent: it doesn't have to accept
the POST, and doesn't know that there is one. Only this slot, or this item, is called
with the POST. Then:

- if it returns a string, as for an error, the page is displayed with it;
- if it returns a `Response`, like a redirection, or raises an error, this is the answer.
  The rest of the page is not rendered;
- a PUT, PATCH or DELETE is answered by the view alone, as in a
  [composed page](../../composed/README.md#the-rules). Without this method, this is a 405;
- **if the page doesn't display this slot, this is a 404**, and no view receives it. The
  `conditions` of a slot or of an item thus protect what is sent to it too. If the page
  itself answers something else, like a redirection to the login, that is the answer.

Some rules:

- **The middlewares of the application receive what was really sent**, a POST to
  `/page/@@slot:name`, and the answer of the slot as that of any view: what it puts in the
  HTTP session is saved, even if it redirects.
- The middlewares in the `pipeline` of the page see its `GET`, and an exception instead
  of the answer of the slot.
- **After an error, the browser is at the address of the slot.** The relative links of the
  page lead elsewhere: on `/page`, `href="edit"` is `/edit`, and it is now `/page/edit`.
  Write absolute ones, with `request.url_for`. A `<form>` of the page without an `action`
  would be sent to the slot: give it `page_url(request, include_query=True)`. The forms of
  `wolfsgi.form` and the composed pages already do.
- The variables of the URL of the page are kept: `/page/@@slot:name?q=1`. A
  `ComposedPage` in a slot reads the same ones as the page: give it its own `selector`.
- The methods of the view need `@responds(formats.HTML)`, above their other decorators,
  for `GET` and `POST`.

A view that also has its own page can be sent there instead, with `embed`, as above.

### Translations

With a [`TranslationService`](../../core/docs/services.md#translations-translationservice), the
`i18n:translate` attributes of the templates are translated in the language of
the client. There is nothing else to do.

### Actions, and other registries

The slots are only one use of the registries. An application often has a list of
actions, which are links with a title and a condition. A registry of its own is
a few lines:

```python
from typing import Any, NamedTuple
from signature_registries import TypedRegistry
from wolfsgi.wsgi import Request


class Actions(TypedRegistry):

    class Types(NamedTuple):
        request: type[Request] = Request
        view: type = Any
        context: type = Any


actions = Actions()
app.services.register_value(Actions, actions)


@actions.register(..., name="home", title="Go home")
def go_home(request, view, context):
    return request.url_for("home")


@route("/actions")
@responds(formats.JSON)
def list_actions(request):
    found = request.get(Actions).match_grouped(request, list_actions, None)
    return {
        action.__metadata__.title: action(request, list_actions, None)
        for action in found.values()
        if not action.__evaluate__(request, list_actions, None)
    }


assert client.get("/actions").json == {"Go home": "http://localhost/"}
```

`__evaluate__` returns the errors of the conditions, if any.

## API

### `wolfsgi.wsgi.rendering`

- `responds(format, *, status=200, responses=None, **options)`: see
  [the formats](../../core/docs/formats.md#api).
- `formats`: those of `wolfsgi.core.formats`, and `HTML(*, resources=None)`. Its
  `serialize` gives the page as it is, its `render` adds the resources.
- `renderer`, or `renderer(template=None, layout_name="")`: the template is a
  name of the `UI`, or a template itself. With a name or a layout, a `UI` is
  required.

The decorators work on functions and on methods.

### `wolfsgi.wsgi.rendering.ui`

- `UI(*, slots=..., subslots=..., layouts=..., templates=..., macros=..., resources=...)`:
  each one is empty by default. The resources are a list: their order is that
  of the page. A `set` is a `TypeError`, as its order changes at each start.
- `ui.resource_url(request, path)`: the URL of a file that the `ResourceManager` serves.
  The path starts with the name of the library. An unknown file is a
  `LookupError`.
- `SlotRegistry`: `request`, `view`, `context`.
- `SubSlotRegistry`: `request`, `manager`, `view`, `context`.
- `LayoutRegistry`: `request`, `view`, `context`.

The method of the registries is
`register(types, name="", *, title="", description="", order=0, classifiers=..., conditions=...)`,
a decorator. A module can create its own registries and give them to the `UI`.

### `wolfsgi.wsgi.rendering.embedded`

- `Embedded`: a service, `url` and `id`. Only for a view displayed in a larger page.
- `embed(request, url, id)`: a context manager. The view called inside has this
  `Embedded`. The `id` is used as it is: see `as_id`.
- `Section`: what a template receives for each view of a larger page: `name`, `title`,
  `url`, `opened`, `content`, `icon` and `description`. The `content` is `None` if the
  view is not displayed.
- `as_id(name)`: any name, as a part of an id.
- `add_to_url(url, name, value)`: the URL with one more variable. If it already has this
  one, its value is replaced.
- `render_view(func, request, **arguments)`: what a method of a view displays, without its
  layout. Its resources are added to the page.
- `show_view(request, view, **arguments)`: what a slot or an item returns, to display an
  `APIView` that can answer. The arguments are given to its methods, like
  `context=context`.

### `wolfsgi.wsgi.rendering.slot_views`

- `page_url(request, include_query=False)`: the path of the page, when the browser is at
  the address of one of its slots. Otherwise `""`, the current address.

### `wolfsgi.wsgi.rendering.templates.Templates`

A dict of templates, by name. They are loaded when they are first used.

- `Templates(path=None)`: those of a folder, and of its subfolders.
- `register(path)`: add those of another folder. A name that already exists is a
  `KeyError`.
- `macro(name, macroname)`: a macro of a template.
- `|`: merge two of them. The right one wins.

### `wolfsgi.wsgi.rendering.html.BoundResources`

What a page needs, for the current request. It is given by `ResourceManager`.

- `add(resource)` and `update(resources)`: add some.
- `apply(body, base_uri="")`: the page, with its tags. `formats.HTML` calls it.
