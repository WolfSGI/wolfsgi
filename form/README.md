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

To have several forms in a page, or a page for each, register them in a
`ComposedPage`: see
[the rendering](../wsgi/docs/rendering.md#pages-made-of-other-views). Nothing changes
in the forms.

To protect the forms against cross-site request forgery, install `TOTPCSRF`: see
[its documentation](src/wolfsgi/form/csrf.py).
