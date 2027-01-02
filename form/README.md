# wolfsgi.form

Forms for the sites of [wolf](https://github.com/WolfSGI/wolfsgi), with
[deform](https://docs.pylonsproject.org/projects/deform/). It works with
`wolfsgi.wsgi`.

```python
import colander
from wolfsgi.form import Form, trigger
from wolfsgi.wsgi import Response
from wolfsgi.wsgi.rendering.ui import UI


ui = UI()


@ui.layouts.register(...)
def layout(request, *, view, context, name, content):
    return content


app.use(ui)


class Login(Form):

    def get_schema(self, request, *, context=None):
        schema = colander.Schema()
        schema.add(colander.SchemaNode(colander.String(), name="name"))
        return schema

    @trigger(name="login", title="Log in")
    def login(self, request, data, *, context=None):
        form = self.get_form(request, context=context)
        values = form.validate(data)
        return Response.redirect(f"/hello/{values['name']}")


app.resolver.router.register("/login")(Login)
```

The form is displayed in the layout of the `UI`. Each `trigger` is a button. A
form that is not valid is displayed again, with its errors.

`get_appstruct` gives the values displayed at first, as they are: they can be incomplete.
Those of `get_initial_data` are checked by the schema.

## The buttons

```python
from prejudice.errors import ConstraintError


def is_admin(request, view, context):
    if "admin" not in request.query:
        raise ConstraintError("Only for the administrators.")


class Edit(Login):

    @trigger(
        name="delete", title="Delete", order=1,
        css="btn btn-danger", conditions=(is_admin,))
    def delete(self, request, data, *, context=None):
        ...  # Delete it.
        return Response.redirect("/")
```

- `css` has the classes of the button.
- The `conditions` are those of a slot: they receive the request, the `view` and the
  `context`. **If one of them refuses, the button is not displayed, and its action is a
  400.**

## A form inside a page

`render_form` displays the form, at first as well as with its errors. Replace it to put
the form in a template, with something else:

```python
from wolfsgi.wsgi.rendering import renderer


class Search(Login):

    @renderer(template="search", layout_name=None)
    def render_form(self, request, form, *, context=None):
        return {"form": form.render(), "results": [...]}
```

The layout is added after it: that is why `layout_name` is `None`.

## Several forms, and their protection

To have several forms in a page, or a page for each, register them in a
`ComposedPage`: see
[`wolfsgi.composed`](../composed/README.md). Nothing changes in the forms.

To protect the forms against cross-site request forgery, install `TOTPCSRF`: see
[its documentation](src/wolfsgi/form/csrf.py).

## A form in a slot

It has a route, like any form, and is sent there. `show_form` displays it in the slot, with
its URL and a name of its own in the page, for its ids:

```python
from wolfsgi.form import show_form


class Newsletter(Login):
    pass


newsletter_form = Newsletter()
app.resolver.router.register("/newsletter")(newsletter_form)


@ui.slots.register(..., name="newsletter")
def newsletter(request, *, view, context, items):
    if view is newsletter_form:
        return ""  # It is already the page.
    return show_form(request, newsletter_form, "/newsletter", "newsletter")
```

**Its errors are displayed in the slot, in the page where it was filled.** They go through
the HTTP session, and are displayed once.

- What `render_form` returns is what is kept, for the time of a redirection. The password
  widgets of deform leave their values out. A file has to be chosen again.
- A form of a `ComposedPage` in a slot works the same way.
- The other arguments are given to the form: `context=context`.

What is left to the application:

- **The route of the form has to be protected itself.** The `conditions` of the slot only
  hide the form.
- **Without the `HTTPSession` middleware, the errors are displayed on the page of the
  form**, here `/newsletter`, and not in the slot.
- **Without `TOTPCSRF`, another site can send the form in the name of the user**, as for any
  form.
- The errors are written in the HTTP session, and start one if there is none. A form sent
  by another site comes without the cookie, most of the time: the new HTTP session replaces
  that of the user, who can be logged out. `TOTPCSRF` doesn't prevent this. To refuse
  these requests, check their `Origin` in a middleware, before `HTTPSession`.
- **A `Wizard` is not made for a slot**: only its first step is displayed there, and the
  next ones are on its own page. Use a single form, rendered at once, with its steps in
  JavaScript.

## A form in several steps

A `Wizard` is a form whose `steps` are filled one by one. Each one has its own
schema:

```python
import colander
from wolfsgi.form.wizard import InvalidStep, Step, Wizard
from wolfsgi.wsgi import Response


class Person(colander.Schema):
    name = colander.SchemaNode(colander.String())
    country = colander.SchemaNode(colander.String())


class Address(colander.Schema):
    city = colander.SchemaNode(colander.String())
    country = colander.SchemaNode(colander.String())


class Subscription(Wizard):
    steps = (
        Step("person", Person(), title="Who are you?"),
        Step("address", Address(), title="Where do you live?"),
    )

    def render(self, request, sections, *, context=None):
        return "".join(
            f"<h2>{section.title}</h2>{section.content}"
            for section in sections if section.opened)

    def validate(self, request, values, *, context=None):
        if values["person"]["country"] != values["address"]["country"]:
            raise InvalidStep("address", {"country": "Not the same country."})

    def conclude(self, request, values, *, context=None):
        ...  # Save the values.
        return Response.redirect("/")


app.resolver.router.register("/subscribe")(Subscription)
```

- **`render` displays the page**: the menu and the form. It receives a section for each
  step, as in a [`ComposedPage`](../composed/README.md), so the same template can be used
  by both, with `@renderer(template="...")`. Only the opened section has a `content`.
- The buttons are `next`, `previous` and `save`. The values of a step are saved once
  they are valid. `previous` goes back even if they are not, without saving them.
- **`validate` checks the values of all the steps together**, before `conclude`. An
  `InvalidStep` displays the form of its step, with a message for each field, and
  another for the whole step: `InvalidStep("address", message="...")`.
- `conclude` receives the values by name of step: `values["person"]["name"]`. The saved
  ones are then forgotten.
- Any step can be opened, with `?step=address`. The wizard doesn't end while a step was
  never saved: `save` leads to the first of them.
- The other forms of the application can be combined with it, as another base class.

### Files, and the other methods

A widget that uploads its files sends a PUT or a DELETE to the URL of its form. The
answer is the one of the form that has this method. **`Wizard` comes first**:

```python
from wolfsgi.form import Form


class UploadingForm(Form):

    def PUT(self, request, *, context=None):
        step = request.get(Step)
        return Response.json({"stored_for": step.name})


class Files(Subscription, UploadingForm):
    pass


app.resolver.router.register("/files")(Files)
```

- The answer is sent as it is. PATCH and DELETE work the same way. Without such a form,
  they are a 405.
- **`Step` is a service: the opened step.** Two steps can have a field with the same
  name, so use the name of the step to keep their files apart.
- `with self.open_step(request, step):` opens another step for the code inside. In
  `conclude`, it finds the files of each one.

### Steps that depend on the values

`get_steps` gives the steps, and `get_data` the values that are already saved:

```python
class Report(Subscription):

    def get_steps(self, request, *, context=None):
        person = self.get_data(request, context=context).get("person", {})
        if person.get("country") == "Germany":
            return self.steps
        return self.steps[:1]
```

`validate` and `conclude` don't receive the values of the steps that no longer apply.
A step that is already saved is not checked again if its own schema changes later: do it
in `validate`. `get_steps` is called several times by request, so build the schemas once,
before.

### Where the values are

They are in the HTTP session, for the path of the page. Two consequences:

- The store of the HTTP session has to give back what it receives. With dates, use the
  `pickle` marshaller, and not `json`.
- **Two tabs with the same URL share their values.** Put an id in the path, such as
  `/subscribe/{draft}`, to separate them.

To keep them elsewhere, such as in a document given by the `context`, replace three
methods:

```python
class EditDocument(Subscription):

    def get_data(self, request, *, context=None):
        return context.values

    def save_step(self, request, step, values, *, context=None):
        context.values = {**context.values, step.name: values}

    def forget(self, request, *, context=None):
        pass  # The document is kept.
```
