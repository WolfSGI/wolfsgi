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

### Pages made of other views

A `ComposedPage` displays views that are registered separately: the parts of a
profile, the tabs of a page. Any module can add one, like a slot.

It chooses the views and calls them. **Its `render` is up to the application**:
it receives a section for each view, and gives the content of the page. A
subclass is often enough for the whole site:

```python
from wolfsgi.core.resolvers import APIView
from wolfsgi.wsgi.composed import ComposedPage


write("tabs.pt", """<nav>
  <a tal:repeat="section sections" href="${section.url}">${section.title}</a>
</nav>
<tal:block repeat="section sections">
  <section tal:condition="section.content is not None"
           tal:content="structure section.content" />
</tal:block>""")
ui.templates |= Templates(Path("templates").resolve())


class Tabs(ComposedPage):

    @renderer(template="tabs")
    def render(self, request, sections, *, context=None):
        return {"sections": sections}


profile = Tabs()
route("/profile")(profile)


@profile.register(..., name="address", title="Address", order=1)
class Address(APIView):

    @responds(formats.HTML)
    @renderer
    def GET(self, request):
        return "<p>Mannheim</p>"


@profile.register(..., name="help", title="Help", order=2)
@responds(formats.HTML)
@renderer
def show_help(request):
    return "<p>Call us.</p>"


answer = client.get("/profile")
assert '<a href="?page=help">Help</a>' in answer
assert "Mannheim" in answer and "Call us." not in answer
assert "Call us." in client.get("/profile?page=help")
```

The variable `page` of the URL tells which one is **opened**, the first one by
default. The views are written as if they were alone: they only lose their
layout. A form of `wolfsgi.form` works without any change.

The `@renderer` of `render` puts no layout: the page already has its own.
Without a template, `render` returns a string.

With `show_all`, all of them are displayed, in an accordion for instance:

```python
write("accordion.pt", """<details tal:repeat="section sections"
         tal:attributes="open 'open' if section.opened else None">
  <summary><i class="${section.icon}"></i> ${section.title}</summary>
  <p>${section.description}</p>
  <div tal:condition="section.content is not None"
       tal:replace="structure section.content" />
  <a tal:condition="section.content is None"
     href="${section.url}">${section.title}</a>
</details>""")
ui.templates |= Templates(Path("templates").resolve())


class Accordion(ComposedPage):

    @renderer(template="accordion")
    def render(self, request, sections, *, context=None):
        return {"sections": sections}


contact = Accordion(show_all=True)
route("/contact")(contact)

contact.register(..., name="address", title="Address", icon="ph-house")(Address)
contact.register(
    ..., name="help", title="Help", order=1, description="By phone")(show_help)

answer = client.get("/contact?page=help")
assert "Mannheim" in answer and "Call us." in answer
assert "ph-house" in answer and "By phone" in answer
assert len(answer.html.find_all("details", open=True)) == 1
```

`show_all` can be only the default. With a `toggle`, the variable of the URL that
has this name replaces it: 1 displays all the views, and 0 only one. The links
of the sections and the forms keep this choice:

```python
settings = Tabs(toggle="all")
route("/settings")(settings)

settings.register(..., name="address", title="Address")(Address)
settings.register(..., name="help", title="Help", order=1)(show_help)

assert "Call us." not in client.get("/settings")
answer = client.get("/settings?all=1")
assert "Mannheim" in answer and "Call us." in answer
assert answer.html.find("a", href="?page=help&all=1")
```

The value is read by
[`as_bool`](request.md#query): `true` or `off` are accepted too, and a malformed
one is a 400. The link that changes it is up to the application,
like `<a href="?all=1">`. **Without a `toggle`, the URL can't change it**: a
page meant to be light can't be asked with all its views.

The same view can be in several pages, as here. A class has an instance in each.

- **The types and the `conditions` are those of the slots.** With the same name,
  the view with the most specific types is taken. If its conditions refuse it, it is
  neither displayed nor opened: this is a 404. A
  [`When`](../../core/docs/resolvers.md#with-simple-functions) is a condition too,
  but its `error` is only for the routes.
- **Only the opened view receives a POST, PUT, PATCH or DELETE.** Without a `page`,
  this is a 400, and a 405 if the view doesn't have this method.
- **After a POST, only the opened view is displayed**, even with `show_all`. The
  others are links. An invalid form is thus alone, with its errors.
- **The answer to a PUT, PATCH or DELETE is the one of the view, as it is**: some
  JSON or some text, for a script. An upload widget can thus use the URL of its
  form.
- **An error of the opened view is the one of the page.** The others can't break
  it: there is only a link, and their `content` is `None`. This is logged, unless
  it is an `HTTPError` or an `HTTPConstraintError`, which is a refusal.
- A `Response` of the opened view, like a redirection, is sent as it is. The
  others are not rendered.
- The status of the `@responds` of a view is ignored. Its resources are added to
  the page, if it is displayed.
- **The `GET` and `POST` of a view need `@responds(formats.HTML)`, above their other
  decorators**: otherwise, registering it is a `TypeError`. A decorator that protects a view goes
  under it:

  ```py
  @responds(formats.HTML)
  @only_admin
  @renderer(template="secret")
  def GET(self, request): ...
  ```

- A HEAD is answered by the `GET` of the page, and an OPTIONS is a 405, as for
  the other routes.

#### A composed page in another one

A `ComposedPage` is a view, so it can be registered in another one. Both read the
same URL: **give each one its own `selector`**, the variable that has the name of
its opened view. It is `page` by default.

```python
security = Tabs(selector="tab")
security.register(..., name="password", title="Password")(show_help)
security.register(..., name="address", title="Address", order=1)(Address)

account = Tabs()
account.register(..., name="help", title="Help")(show_help)
account.register(..., name="security", title="Security", order=1)(security)
route("/account")(account)

answer = client.get("/account?page=security&tab=address")
assert "Mannheim" in answer
assert answer.html.find("a", href="?page=security&tab=password")
```

If both had `page`, `?page=security` would be read by the two of them. This is a
`ValueError`, that tells the URL of the page to correct. **It is only raised when
the inner page is displayed**, not when it is registered: a page can receive others
later. With `show_all`, if another view is opened, the error is only logged, like
that of any view.

The same page can be registered in several ones, and as a route too: its links
are those of the place where it is displayed. A view that writes its own links
finds it with the service `ComposedPath`:

```python
from wolfsgi.wsgi.composed import ComposedPath


@account.register(..., name="where", title="Where", order=2)
@responds(formats.HTML)
@renderer
def show_place(request):
    return f"<p>{request.get(ComposedPath)[-1].url}</p>"


assert "<p>?page=where</p>" in client.get("/account?page=where")
```

With the same `toggle`, they change together: `?all=1` displays all the views of
both. Give them different names to change them separately.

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
- `SlotRegistry`: `request`, `view`, `context`.
- `SubSlotRegistry`: `request`, `manager`, `view`, `context`.
- `LayoutRegistry`: `request`, `view`, `context`.

The method of the registries is
`register(types, name="", *, title="", description="", order=0, classifiers=..., conditions=...)`,
a decorator. A module can create its own registries and give them to the `UI`.

### `wolfsgi.wsgi.composed`

- `ComposedPage(*, selector="page", show_all=False, toggle=None)`: an instance of a
  subclass is a view.
  - `selector`: the variable of the URL that has the name of the opened view.
    Each nested page needs its own.
  - `show_all`: display all the views, for a GET.
  - `toggle`: the variable of the URL that replaces `show_all`, a boolean.
  - `register(types, name, *, icon="", title="", description="", order=0, classifiers=..., conditions=...)`:
    a decorator. The types are `request`, `view` and `context`. The `view` is the
    `ComposedPage`.
  - `render(request, sections, *, context=None)`: the content of the page, to be
    written in a subclass. A string, or what its `@renderer` expects.
- `ComposedPath`: a service, only for the views of a `ComposedPage`. A tuple with
  a `ComposedLevel` for each composed page crossed to reach the view, the last one
  being its own: `page`, `url` and `first_id`, the first number for the ids of a
  form.
- `Section`: `name`, `title`, `url`, `opened`, `content`, `icon` and
  `description`.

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
