"""A form in a slot, that is sent to its own route.

Its action is called there, like that of any form. If something has to be
displayed, like the errors, it goes through the HTTP session to the page where
the form was filled, and is displayed there, once, by the slot.
"""
import re
from collections.abc import Callable
from urllib.parse import quote
from http_session import Session
from kettu.datastructures import Data
from wolfsgi.core.abc.request import QUERY_CHARACTERS, RequestProtocol
from wolfsgi.core.abc.response import ResponseProtocol
from wolfsgi.core.resolvers import APIView
from wolfsgi.wsgi.rendering.embedded import (
    Embedded, add_to_url, embed, render_view)


# In the URL of the form, the page to return to.
PAGE = "__page__"

# In the HTTP session. There is only one: the browser reads it at once.
KEY = "wolfsgi.form.answer"


def show_form(
        request: RequestProtocol, form: APIView, url: str, id: str,
        **arguments) -> str:
    """What a slot returns to display a form that has its own route::

        @ui.slots.register(..., name="newsletter")
        def newsletter(request, *, view, context, items):
            return show_form(request, form, "/newsletter", "newsletter")
    """
    with embed(request, add_to_url(url, PAGE, get_path(request)), id):
        return render_view(form.GET, request, **arguments)


def get_path(request: RequestProtocol) -> str:
    """The current address, in the application."""
    return request.uri()[len(request.application_uri):]


def send_back(
        request: RequestProtocol, action: Callable[[], str | ResponseProtocol]
) -> str | ResponseProtocol:
    """Call the action. What it displays is for the page of the slot."""
    page = request.query.get(PAGE)
    formid = dict(request.get(Data).form or ()).get("__formid__")
    # Nothing else: a script of the form can contain it.
    found = re.fullmatch(r"form-([a-zA-Z0-9_-]+)", str(formid))
    if page is None or not found:
        return action()

    # As in the slot: the same ids, and the same address.
    outer = request.get(Embedded, default=None)
    url = f"{request.root_path}{get_path(request)}"
    request.services.register_local_value(Embedded, Embedded(url, found[1]))
    try:
        content = action()
    finally:
        request.services.register_local_value(Embedded, outer)

    session = request.get(Session, default=None)
    if session is None or not isinstance(content, str):
        return content
    # Whatever it contains, this is a path: it never leads to another site.
    page = f"/{quote(page.lstrip('/'), safe=QUERY_CHARACTERS)}"
    session[KEY] = {"page": page, "id": found[1], "content": content}
    return request.response_cls.redirect(f"{request.root_path}{page}")


def take_back(request: RequestProtocol) -> str | None:
    """What the action displayed, if it is for this form, in this page."""
    embedded = request.get(Embedded, default=None)
    if embedded is None or f"{PAGE}=" not in embedded.url:
        return None
    session = request.get(Session, default=None)
    answer = session and session.get(KEY)
    if (not answer or answer["id"] != embedded.id
            or answer["page"] != get_path(request)):
        return None
    del session[KEY]
    return answer["content"]
