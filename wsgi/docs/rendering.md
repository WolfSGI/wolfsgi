# Rendering

A view can return a string or a dict, and let a decorator make the `Response`.
Nothing here is required: `Response.html` and `Response.json` are enough for a
small application.

```python
from pathlib import Path
from webtest import TestApp
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.core.resolvers.routing import RouteResolver


app = Application(resolver=RouteResolver())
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

`@responds` makes the `Response`, in a format:

| Format         | The view returns | Its options |
|----------------|------------------|-------------|
| `formats.JSON` | a dict or a list | |
| `formats.HTML` | a string         | `resources`: those of [the page](#the-resources-of-a-page) |
| `formats.CSV`  | some rows: lists, or dicts with `columns` | `columns`, `delimiter` |
| `formats.Raw`  | a body: some text, some bytes or a stream | `content_type`, required |

`@renderer` fills a template from a dict, or puts a string in a layout. It gives
**a string**: put it under `@responds(formats.HTML)`.

They leave a `Response` untouched: a view can return a redirection instead of
its content.

Their order, from the top: `register`, `@responds`, `@renderer`, `@ondemand`,
then the view.

### The status

It is a 200, unless `@responds` has another one. A view that has several returns
a `Response` for the others:

```python
stored = {}


@route("/heroes/{name}", methods=["PUT"])
@responds(formats.JSON, status=201)
def put_hero(request):
    name = request.params["name"]
    if name in stored:
        return Response.json({"name": name})
    stored[name] = True
    return {"name": name}


assert client.put("/heroes/Ana").status_int == 201
assert client.put("/heroes/Ana").status_int == 200
```

### Your own format

It is a class with a `serialize` method, made once for each view with the options
of `@responds`:

```python
from kettu.headers import ContentType


class Lines(formats.Format):
    content_type = ContentType("text/plain", {"charset": "utf-8"})

    def __init__(self, *, separator="\n"):
        self.separator = separator

    def serialize(self, data):
        return self.separator.join(data)


@route("/names")
@responds(Lines, separator=", ")
def names(request):
    return ["Ana", "Zorro"]


assert client.get("/names").text == "Ana, Zorro"
```

If the body depends on the request, write `render(self, request, data)` too. This
is what `formats.HTML` does, to add the URLs of its resources.

### Without a request

`serialize` works anywhere: to write a file, to attach it to a mail, or for a
view that makes its own `Response`.

```python
export = formats.CSV(columns=("name", "age"))
Path("heroes.csv").write_text(
    export.serialize([{"name": "Ana", "age": 3}]), newline="")

assert Path("heroes.csv").read_bytes() == b"name,age\r\nAna,3\r\n"
```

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
nothing is added.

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

### Translations

With a [`TranslationService`](../../core/docs/services.md#translations-translationservice), the
`i18n:translate` attributes of the templates are translated in the language of
the visitor. There is nothing else to do.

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

- `responds(format, *, status=200, responses=None, **options)`: the options are
  those of the format. The `responses` only describe the other answers.
- `formats`: `JSON`, `HTML`, `CSV`, `Raw`, and `Format` to make another one.
  - `serialize(data)`: the data in this format. The only method to write.
  - `render(request, data)`: the body of a response. By default, `serialize`.
- `renderer`, or `renderer(template=None, layout_name="")`: the template is a
  name of the `UI`, or a template itself. With a name or a layout, a `UI` is
  required.

They work on functions and on methods.

### `wolfsgi.wsgi.rendering.ui`

- `UI(*, slots=..., subslots=..., layouts=..., templates=..., macros=..., resources=...)`:
  each one is empty by default. The resources are a list: their order is that
  of the page. A `set` is a `TypeError`, as its order changes at each start.
- `SlotRegistry`: `request`, `view`, `context`.
- `SubSlotRegistry`: `request`, `manager`, `view`, `context`.
- `LayoutRegistry`: `request`, `view`, `context`.

The method of the registries is
`register(types, name="", *, title="", description="", order=0, classifiers=..., conditions=...)`,
a decorator. A module can create its own registries and give them to the `UI`.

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
