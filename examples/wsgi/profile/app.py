"""The profile of a user: a page made of other views, added by any package."""
from dataclasses import dataclass
from typing import NamedTuple
import colander
import deform
from authsources.identity import User
from wolfsgi.core.decorators import ondemand
from wolfsgi.core.when import When
from wolfsgi.form import Form, trigger
from wolfsgi.wsgi import Application, Request, Response
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi.rendering.composed import ComposedPage
from wolfsgi.wsgi.rendering.templates import Templates
from wolfsgi.wsgi.rendering.ui import UI


class Person(NamedTuple):
    id: str
    couser: bool


User.register(Person)


def find_user(svcs_container) -> Person:
    """The service `User`: `wolfsgi.wsgi.auth` gives it in a real site."""
    name = svcs_container.get(Request).environ.get("REMOTE_USER", "ana")
    return Person(name, couser=name == "couser")


class EnabledPages(frozenset):
    """The names of the pages that this site shows: a service."""


@dataclass(frozen=True)
class enabled:
    name: str

    def __call__(self, request):
        return self.name in request.get(EnabledPages)


@ondemand
def is_owner(user: User):
    """A co-user manages no other user."""
    return not user.couser


class Tabs(ComposedPage):

    @renderer(template="tabs")
    def render(self, request, sections, *, context=None):
        return {"sections": sections}


# One page at a time, or all of them with `?all=1`.
profile = Tabs(toggle="all")


@profile.register(..., name="default", title="Your data")
@responds(formats.HTML)
@renderer
def show_summary(request):
    return "<p>Welcome to your account.</p>"


class ProfileForm(Form):

    @trigger(name="save", title="Save")
    def save(self, request, data, *, context=None):
        form = self.get_form(request, context=context)
        form.validate(data)
        return Response.redirect(form.action)


@profile.register(
    ..., name="password", title="Change the password", order=1,
    conditions=(When(enabled("password")),))
class ChangePassword(ProfileForm):

    def get_schema(self, request, *, context=None):
        schema = colander.Schema()
        schema.add(colander.SchemaNode(
            colander.String(), name="password",
            widget=deform.widget.PasswordWidget()))
        return schema


@profile.register(
    ..., name="messaging", title="Notifications", order=2,
    conditions=(When(enabled("messaging")),))
class SelectMessaging(ProfileForm):

    def get_schema(self, request, *, context=None):
        schema = colander.Schema()
        schema.add(colander.SchemaNode(
            colander.Set(), name="channels",
            widget=deform.widget.CheckboxChoiceWidget(
                values=[("email", "E-mail"), ("sms", "SMS")]),
            validator=colander.Length(min=1)))
        return schema


# This one could be in another package, that only imports `profile`.
@profile.register(
    ..., name="cousers", title="Co-users", order=3,
    conditions=(When(enabled("cousers"), is_owner),))
@responds(formats.HTML)
@renderer
def list_cousers(request):
    return "<ul><li>Bob</li></ul>"


def create_app(*pages) -> Application:
    app = Application()
    app.services.register_value(EnabledPages, EnabledPages(pages))
    app.services.register_factory(User, find_user)
    ui = UI(templates=Templates("templates"))
    app.use(ui)

    @ui.layouts.register(..., name="")
    def layout(request, *, view, context, name, content):
        return f"<html><body><h1>Your account</h1>{content}</body></html>"

    app.resolver.router.register("/", name="profile")(profile)
    return app
