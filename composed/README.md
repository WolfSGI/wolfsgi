# wolfsgi.composed

Pages made of other views, for the sites of [wolf](https://github.com/WolfSGI/wolfsgi). It
works with `wolfsgi.wsgi`.

A `ComposedPage` displays views that are registered separately: the parts of a
profile, the tabs of a page. Any module can add one, like a slot.

It chooses the views and calls them. **Its `render` is up to the application**:
it receives a section for each view, and gives the content of the page. A
subclass is often enough for the whole site:

```python
from pathlib import Path
from webtest import TestApp
from wolfsgi.composed import ComposedPage
from wolfsgi.core.resolvers import APIView
from wolfsgi.wsgi import Application
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi.rendering.templates import Templates
from wolfsgi.wsgi.rendering.ui import UI


def write(name, content):
    """The templates are files: this page writes its own."""
    path = Path("templates", name)
    path.parent.mkdir(exist_ok=True)
    path.write_text(content)


write("tabs.pt", """<nav>
  <a tal:repeat="section sections" href="${section.url}">${section.title}</a>
</nav>
<tal:block repeat="section sections">
  <section tal:condition="section.content is not None"
           tal:content="structure section.content" />
</tal:block>""")
ui = UI(templates=Templates(Path("templates").resolve()))


@ui.layouts.register(..., name="")
def layout(request, *, view, context, name, content):
    return f"<html><body>{content}</body></html>"


app = Application()
app.use(ui)
client = TestApp(app)
route = app.resolver.router.register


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
layout. A form of [`wolfsgi.form`](../form/README.md) works without any change.

The `@renderer` of `render` puts no layout: the page already has its own.
Without a template, `render` returns a string.

## All the views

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
[`as_bool`](../wsgi/docs/request.md#query): `true` or `off` are accepted too, and a malformed
one is a 400. The link that changes it is up to the application,
like `<a href="?all=1">`. **Without a `toggle`, the URL can't change it**: a
page meant to be light can't be asked with all its views.

The same view can be in several pages, as here. A class has an instance in each.

## The rules

- **The types and the `conditions` are those of
  [the slots](../wsgi/docs/rendering.md#slots).** With the same name,
  the view with the most specific types is taken. If its conditions refuse it, it is
  neither displayed nor opened: this is a 404. A
  [`When`](../core/docs/resolvers.md#with-simple-functions) is a condition too,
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

## A composed page in another one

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
finds it with the service
[`Embedded`](../wsgi/docs/rendering.md#a-view-in-a-larger-page):

```python
from wolfsgi.wsgi.rendering.embedded import Embedded


@account.register(..., name="where", title="Where", order=2)
@responds(formats.HTML)
@renderer
def show_place(request):
    return f"<p>{request.get(Embedded).url}</p>"


assert "<p>?page=where</p>" in client.get("/account?page=where")
```

With the same `toggle`, they change together: `?all=1` displays all the views of
both. Give them different names to change them separately.

## API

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
- The sections are some
  [`Section`](../wsgi/docs/rendering.md#wolfsgiwsgirenderingembedded).
