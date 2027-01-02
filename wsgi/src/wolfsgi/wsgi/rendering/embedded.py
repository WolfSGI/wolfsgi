"""What a view needs to know to be displayed in a larger page.

The page that displays it gives it, and the view reads it, like a form. None of
them knows the other.
"""
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import NamedTuple
from urllib.parse import quote, unquote_plus
from wolfsgi.core.abc.request import RequestProtocol
from wolfsgi.core.decorators import responds
from wolfsgi.wsgi.rendering.html import BoundResources
from wolfsgi.wsgi.rendering.renderer import Renderer
from wolfsgi.wsgi.response import Response


class Embedded(NamedTuple):
    """Where the view being called is, in a larger page: a service.

    It is missing, or None, for a view that is alone in its page.
    """
    # What leads to this view: "?page=bank".
    url: str
    # Its own in the whole page, to make the ids of the HTML: "bank".
    id: str


class Section(NamedTuple):
    """A view of a larger page, as what displays the page receives it."""
    name: str
    title: str
    url: str
    opened: bool
    # None if the view is not displayed: there is only its link.
    content: str | None
    icon: str = ""
    description: str = ""


@contextmanager
def embed(request: RequestProtocol, url: str, id: str) -> Iterator[None]:
    """Call a view in a larger page, like a form in a slot::

        with embed(request, "/newsletter", "newsletter"):
            return newsletter.get_form(request).render()
    """
    outer = request.get(Embedded, default=None)
    if outer:
        # Never "__" in `as_id`: "a" in "b" is not "b-a".
        id = f"{outer.id}__{id}"
    request.services.register_local_value(Embedded, Embedded(url, id))
    try:
        yield
    finally:
        # That of the page again.
        request.services.register_local_value(Embedded, outer)


def as_id(name: str) -> str:
    """A name without what an id of HTML, or a selector of CSS, can't have."""
    return re.sub(
        r"[^a-zA-Z0-9-]", lambda found: f"_{ord(found[0]):x}", name)


def add_to_url(url: str, name: str, value: str) -> str:
    """A URL with one more variable, or with another value for it."""
    path, _, query = url.partition("?")
    variables = [
        variable for variable in query.split("&")
        if variable and unquote_plus(variable.partition("=")[0]) != name]
    variables.append(f"{name}={quote(value, safe='')}")
    return f"{path}?{'&'.join(variables)}"


def render_view(
        func: Callable, request: RequestProtocol, **arguments
) -> str | Response:
    """What the method of a view displays, to be put in a larger page.

    It loses its layout, and the page receives its resources. The method needs
    `@responds(formats.HTML)`, above its other decorators.
    """
    if Renderer.find(func):
        arguments["layout_name"] = None
    content = responds.raw(func, request, **arguments)
    resources = responds.find(func).format.resources
    if resources and not isinstance(content, Response):
        needed = request.get(BoundResources, default=None)
        # Without a `ResourceManager`, the format of the page warns.
        if needed is not None:
            needed.update(resources)
    return content
