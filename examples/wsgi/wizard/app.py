"""The report of an accident: a form in several steps, checked as a whole."""
import datetime
import pathlib
import pickle
import colander
import http_session_file
from html import escape
from wolfsgi.form.wizard import InvalidStep, Step, Wizard
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.middlewares import HTTPSession
from wolfsgi.wsgi.rendering import renderer
from wolfsgi.wsgi.rendering.templates import Templates
from wolfsgi.wsgi.rendering.ui import UI


class PersonSchema(colander.Schema):
    name = colander.SchemaNode(colander.String())
    birthdate = colander.SchemaNode(colander.Date())


class GuardianSchema(colander.Schema):
    guardian = colander.SchemaNode(colander.String())


class AccidentSchema(colander.Schema):
    date = colander.SchemaNode(colander.Date())
    description = colander.SchemaNode(colander.String())


def is_minor(birthdate: datetime.date) -> bool:
    today = datetime.date.today()
    birthday = (today.month, today.day) >= (birthdate.month, birthdate.day)
    return today.year - birthdate.year - (not birthday) < 18


class AccidentReport(Wizard):

    steps = (
        Step("person", PersonSchema(), title="The person",
             description="Who had the accident?"),
        Step("guardian", GuardianSchema(), title="The guardian",
             description="Who is responsible for this minor?"),
        Step("accident", AccidentSchema(), title="The accident"),
    )

    @renderer(template="steps")
    def render(self, request, sections, *, context=None):
        return {"sections": sections}

    def get_steps(self, request, *, context=None):
        """The guardian is only asked for a minor."""
        person = self.get_data(request, context=context).get("person")
        minor = person is not None and is_minor(person["birthdate"])
        return [
            step for step in self.steps if step.name != "guardian" or minor]

    def validate(self, request, values, *, context=None):
        if values["accident"]["date"] < values["person"]["birthdate"]:
            raise InvalidStep(
                "person", {"birthdate": "This is after the accident."})

    def conclude(self, request, values, *, context=None):
        # A real site would save the report here.
        name = escape(values["person"]["name"])
        return Response.html(f"<p>Thank you, {name}.</p>")


def create_app(sessions: pathlib.Path) -> Application:
    app = Application(middlewares=[
        HTTPSession(
            # The values have dates, that JSON would not give back.
            store=http_session_file.FileStore(sessions, 3000, pickle),
            secret="secret",
            salt="salt",
            secure=False,
        )
    ])
    ui = UI(templates=Templates("templates"))
    app.use(ui)

    @ui.layouts.register(..., name="")
    def layout(request, *, view, context, name, content):
        return f"<html><body><h1>Your report</h1>{content}</body></html>"

    app.resolver.router.register("/", name="report")(AccidentReport)
    return app
