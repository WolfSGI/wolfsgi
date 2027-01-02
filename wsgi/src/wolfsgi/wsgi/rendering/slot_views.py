"""The views that only live in a slot, like a form: `/page/@@slot:name`.

This is the address of the slot, and `/page/@@slot:manager/item` that of an
item. The page is only what is displayed around: it is always asked with a GET.
A slot displays such a view with `show_view`, in `embedded`.
"""
from dataclasses import dataclass
from urllib.parse import quote
from kettu.exceptions import HTTPError
from kettu.types import HTTPMethod
from wolfsgi.core.abc.request import QUERY_CHARACTERS
from wolfsgi.wsgi.request import Request
from wolfsgi.wsgi.response import Response


PREFIX = "/@@slot:"

# They only display the page. An OPTIONS is for the page too.
FOR_THE_PAGE = {"GET", "HEAD", "OPTIONS"}


@dataclass(slots=True)
class SlotRequest:
    """What was sent to the address of a slot: a service.

    It is missing when the browser is at the address of the page.
    """
    # "name", or "manager/item".
    slot: str
    method: HTTPMethod
    # The path of the page, quoted.
    page: str
    called: bool = False
    # What is sent instead of the page: a redirection, or an error.
    answer: Response | Exception | None = None


class SlotAnswer(Exception):
    """The rest of the page is not needed.

    The answer is in the `SlotRequest`, and not here: a page can go on without
    the views that fail, and a template raises a copy of the errors.
    """


def get_page(request: Request) -> str:
    return request.root_path + quote(request.path)


def get_query(request: Request) -> str:
    """The variables of the page, which needs them to be the same again."""
    query = request.querystring.encode("latin-1")
    return f"?{quote(query, safe=QUERY_CHARACTERS)}" if query else ""


def page_url(request: Request, include_query: bool = False) -> str:
    """Where the links and the forms of the page lead.

    This is "", the current address, unless it is the one of a slot.
    """
    sent = request.get(SlotRequest, default=None)
    if sent is None:
        return ""
    return f"{sent.page}{get_query(request)}" if include_query else sent.page


def set_target(request: Request, method: str, path: str) -> None:
    request.environ["REQUEST_METHOD"] = method
    request.environ["PATH_INFO"] = path
    # It may already have been read.
    request.__dict__.pop("path", None)


def slot_views(handler):
    """A middleware, after all the others: `UI` adds it by itself.

    The others receive what was really sent, and the answer of the slot as that
    of any view: `HTTPSession` saves the HTTP session before a redirection.
    """
    def slot_views_middleware(request, *args, **kwargs):
        page, found, slot = request.path.partition(PREFIX)
        if not found:
            return handler(request, *args, **kwargs)

        method, path = request.method, request.environ["PATH_INFO"]
        set_target(
            request, method if method in FOR_THE_PAGE else "GET",
            path.partition(PREFIX)[0] or "/")
        sent = SlotRequest(slot, method, get_page(request))
        request.services.register_local_value(SlotRequest, sent)
        try:
            response = handler(request, *args, **kwargs)
        except SlotAnswer:
            pass
        finally:
            set_target(request, method, path)
        if isinstance(sent.answer, Exception):
            raise sent.answer
        if sent.answer is not None:
            return sent.answer
        if (method not in FOR_THE_PAGE and not sent.called
                and response.status < 300):
            # It is not in this page, or not for this user. Otherwise, the page
            # itself tells why, like a redirection to the login.
            raise HTTPError(404)
        return response

    return slot_views_middleware
