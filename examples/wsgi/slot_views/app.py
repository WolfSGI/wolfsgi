"""A newspaper whose slots answer by themselves: see `slots.py`.

The newsletter and the votes are on all the pages, and have no route.
"""
import pathlib
import colander
import http_session_file
from html import escape
from http_session import Session
from wolfsgi.core.resolvers import APIView
from wolfsgi.form import Form, trigger
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.middlewares import HTTPSession
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi.rendering.embedded import Embedded
from wolfsgi.wsgi.rendering.templates import Templates
from wolfsgi.wsgi.rendering.ui import UI
from .slots import show_view, slot_views


ui = UI(templates=Templates("templates"))


@ui.layouts.register(..., name="")
@renderer(template="layout", layout_name=None)
def layout(request, *, view, context, name, content):
    return {"content": content}


# A form in a slot: its errors are displayed there.

class Newsletter(Form):

    def get_schema(self, request, *, context=None):
        schema = colander.Schema()
        schema.add(colander.SchemaNode(
            colander.String(), name="mail", validator=colander.Email()))
        return schema

    @trigger(name="subscribe", title="Subscribe")
    def subscribe(self, request, data, *, context=None):
        values = self.get_form(request, context=context).validate(data)
        request.get(Session)["mail"] = values["mail"]
        return Response.redirect(request.uri())


newsletter_form = Newsletter()


@ui.slots.register(..., name="newsletter")
def newsletter(request, *, view, context, items):
    if mail := request.get(Session).get("mail"):
        return f"<p>The next one is for {escape(mail)}.</p>"
    return show_view(request, newsletter_form, "newsletter")


# A view in an item of a slot: any `APIView` can answer.

class Vote(APIView):

    @responds(formats.HTML)
    def GET(self, request):
        url, id = request.get(Embedded)
        votes = request.get(Session).get("votes", 0)
        return (f'<form id="{id}" action="{escape(url)}" method="post">'
                f'<button>I like it ({votes})</button></form>')

    @responds(formats.HTML)
    def POST(self, request):
        session = request.get(Session)
        session["votes"] = session.get("votes", 0) + 1
        return Response.redirect(request.uri())


vote = Vote()


@ui.slots.register(..., name="tools")
class Tools:

    def __call__(self, request, *, view, context, items):
        return "".join(
            item(request, manager=self, view=view, context=context)
            for item in items)


@ui.subslots.register({"manager": Tools}, name="vote")
def vote_item(request, manager, view, context):
    return show_view(request, vote, "tools/vote")


# The pages don't know what their slots do, and only accept a GET.

@responds(formats.HTML)
@renderer
def index(request):
    url = request.url_for("article", name="zorro")
    return f'<h1>The news</h1><a href="{url}">Zorro is back</a>'


@responds(formats.HTML)
@renderer
def article(request):
    return f"<h1>{escape(request.params['name'])}</h1>"


def create_app(sessions: pathlib.Path) -> Application:
    app = Application(middlewares=[
        HTTPSession(
            store=http_session_file.FileStore(sessions, 3000),
            secret="secret",
            salt="salt",
            secure=False,
        ),
        # The last one.
        slot_views,
    ])
    app.use(ui)
    app.resolver.router.register("/", name="index")(index)
    app.resolver.router.register("/articles/{name}", name="article")(article)
    return app
