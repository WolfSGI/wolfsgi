"""Views that only live in a slot, and answer there: `/page/@@slot:name`.

This is an example, and not a feature of wolfsgi: an application can do it by
itself, but there are many pieces for what it gives. The POST is answered in
the middle of the page that displays it, so:

- the page has to be asked with a GET, whatever was sent;
- a redirection has to get out of the templates that are being rendered;
- if the page doesn't have this slot, this is only known at the end.

**To put a form in a slot, use `show_form` of `wolfsgi.form`**: the form has its
own route, and its errors come back to the page. Here, nothing has a route but
the pages, and the conditions of a slot also protect what is sent to it.

Only GET and POST are handled. At the address of a slot, a form of the page
without an `action` would be sent to the slot, and the relative links lead
elsewhere: write them all.
"""
from dataclasses import dataclass
from urllib.parse import quote
from kettu.exceptions import HTTPError
from wolfsgi.core.resolvers import APIView
from wolfsgi.wsgi import Request, Response
from wolfsgi.wsgi.rendering.embedded import as_id, embed, render_view


PREFIX = "/@@slot:"


@dataclass
class SlotRequest:
    """What was sent to a slot: a service, for the time of the request."""
    # Its name, or "manager/item".
    slot: str
    # If the slot was in the page.
    found: bool = False
    # What is sent instead of the page.
    response: Response | None = None


class SlotAnswer(Exception):
    """Leave the page: the slot has its own response, in the `SlotRequest`."""


def set_target(request: Request, method: str, path: str) -> None:
    request.environ["REQUEST_METHOD"] = method
    request.environ["PATH_INFO"] = path
    # Read again in the environ next time.
    del request.path


def slot_views(handler):
    """A middleware: **the last one**, just around the pages.

    The others receive the response of the slot as that of any view. Before
    `HTTPSession`, a redirection would go through it as an error, and the HTTP
    session would not be saved.
    """
    def slot_views_middleware(request):
        method, path = request.method, request.environ["PATH_INFO"]
        page, is_slot, _ = path.partition(PREFIX)
        if not is_slot or method not in ("GET", "POST"):
            return handler(request)

        sent = SlotRequest(request.path.partition(PREFIX)[2])
        if method == "POST":
            request.services.register_local_value(SlotRequest, sent)
        set_target(request, "GET", page or "/")
        try:
            response = handler(request)
        except SlotAnswer:
            return sent.response
        finally:
            set_target(request, method, path)
        if method == "POST" and not sent.found and response.status < 300:
            # Not in this page, or not for this user.
            raise HTTPError(404)
        return response

    return slot_views_middleware


def show_view(request: Request, view: APIView, slot: str, **arguments) -> str:
    """What the slot returns. `slot` is its name, or "manager/item".

    The request that the view receives is that of the page: `request.uri()` is
    where a redirection leads back to it.
    """
    page, mark, query = request.uri().partition("?")
    url = f"{page.rstrip('/')}{PREFIX}{quote(slot)}{mark}{query}"
    sent = request.get(SlotRequest, default=None)
    method = view.GET
    if sent is not None and sent.slot == slot and not sent.found:
        sent.found = True
        method = view.POST
    with embed(request, url, "__".join(map(as_id, slot.split("/")))):
        content = render_view(method, request, **arguments)
    if isinstance(content, Response):
        sent.response = content
        raise SlotAnswer
    return content
