"""Pages made of other views: one at a time, or all of them.

See the README of the package.
"""
import structlog
from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any, NamedTuple
from urllib.parse import parse_qs, urlsplit
from beartype import beartype
from kettu.exceptions import HTTPError
from signature_registries import TypedRegistry, by_order
from wolfsgi.core.abc.request import RequestProtocol
from wolfsgi.core.decorators import responds
from wolfsgi.core.errors import WITH_STATUS
from wolfsgi.core.resolvers import APIView
from wolfsgi.core.resolvers.routing import get_endpoints
from wolfsgi.wsgi.rendering import formats
from wolfsgi.wsgi.rendering.embedded import (
    Embedded, Section, add_to_url, as_id, embed)
from wolfsgi.wsgi.rendering.html import BoundResources
from wolfsgi.wsgi.rendering.renderer import Renderer, renderer
from wolfsgi.wsgi.response import Response


__all__ = ["ComposedPage", "SubPages"]


logger = structlog.get_logger("wolfsgi.composed")


# What the opened view returns for the other methods is sent as it is.
DISPLAYED = {"GET", "POST"}


class SubPages(TypedRegistry):
    """The views of a composed page."""

    @beartype
    class Types(NamedTuple):
        request: type[RequestProtocol] = RequestProtocol
        view: type = Any
        context: type = Any


class ComposedPage(ABC, APIView):
    """A page that displays one of its views, chosen by the URL, or all::

        class Tabs(ComposedPage):

            @renderer(template="tabs")
            def render(self, request, sections, *, context=None):
                return {"sections": sections}


        profile = Tabs()

        @profile.register(..., name="address", title="Address")
        class Address(Form):
            ...

    The views are written as if they were alone: they only lose their layout.

    One of them can be another `ComposedPage`. Both read the same URL, so each
    one needs its own `selector`. Otherwise, this is a `ValueError`.
    """

    def __init__(
            self, *, selector: str = "page", show_all: bool = False,
            toggle: str | None = None):
        self.subpages = SubPages()
        # The variable of the URL that has the name of the opened view.
        self.selector = selector
        self.show_all = show_all
        # The variable of the URL that replaces `show_all`: a boolean.
        self.toggle = toggle

    def register(self, types, name: str, **metadata):
        """Add a view, like a slot. It can also have an `icon`."""
        def register_view(component):
            # As with a router, there is a single instance of a class.
            endpoints = {
                method: func for func, methods in get_endpoints(component)
                for method in methods}
            for method in DISPLAYED & endpoints.keys():
                # `raw` would skip any other decorator, like a protection.
                if not responds.find(
                        endpoints[method], formats.HTML, outermost=True):
                    raise TypeError(
                        f"{component!r} needs @responds(formats.HTML) above "
                        "its other decorators.")
            self.subpages.register(types, name, **metadata)(endpoints)
            return component

        return register_view

    def get_choice(self, request) -> bool | None:
        """What the URL says of `show_all`, if it can and does."""
        if self.toggle:
            return request.query.as_bool(self.toggle, None)

    def get_url(self, request, name: str) -> str:
        outer = request.get(Embedded, default=None)
        url = add_to_url(outer.url if outer else "", self.selector, name)
        choice = self.get_choice(request)
        if choice is None:
            return url
        return add_to_url(url, self.toggle, str(int(choice)))

    @responds(formats.HTML)
    @renderer
    def GET(self, request, *, context=None) -> str | Response:
        return self.compose(request, "GET", context)

    @responds(formats.HTML)
    @renderer
    def POST(self, request, *, context=None) -> str | Response:
        return self.compose(request, "POST", context)

    def PUT(self, request, *, context=None) -> Response:
        """The answer of the opened view, as it is."""
        return self.compose(request, request.method, context)

    PATCH = DELETE = PUT

    def compose(self, request, method: str, context) -> str | Response:
        outer = request.get(Embedded, default=None)
        if outer and self.selector in parse_qs(
                urlsplit(outer.url).query, keep_blank_values=True):
            raise ValueError(
                f"{outer.url}: this composed page needs another selector "
                f"than {self.selector!r}, used by the one that has it.")
        # Only the resolvers with a context give one to the views.
        arguments = {} if context is None else {"context": context}
        found = self.subpages.match_grouped(request, self, context)
        subpages = {
            name: page for name, page in sorted(
                found.items(), key=lambda item: by_order(item[1]))
            if not page.__evaluate__(request, view=self, context=context)}

        choice = self.get_choice(request)
        show_all = method == "GET" and (
            self.show_all if choice is None else choice)
        opened = request.query.get(self.selector)
        if opened is None and method != "GET":
            raise HTTPError(400)
        if opened is None and not show_all:
            opened = next(iter(subpages), "")
        if opened is not None and opened not in subpages:
            raise HTTPError(404)

        contents = {}
        if opened is not None:
            # First: if it is a redirection, nothing else is rendered.
            content = self.call(subpages[opened], method, request, arguments)
            if method not in DISPLAYED or isinstance(content, Response):
                return content
            contents[opened] = content
        if show_all:
            for name, page in subpages.items():
                if name != opened:
                    contents[name] = self.include(
                        name, page, request, arguments)

        # The layout is that of the whole page.
        if Renderer.find(self.render):
            arguments["layout_name"] = None
        return self.render(request, [
            Section(
                name, page.__metadata__.title or name,
                self.get_url(request, name), name == opened,
                contents.get(name),
                page.__metadata__.data.get("icon", ""),
                page.__metadata__.description)
            for name, page in subpages.items()
        ], **arguments)

    def include(self, name: str, page, request, arguments) -> str | None:
        """The content of a view that is not opened, or None: only a link."""
        try:
            content = self.call(page, "GET", request, arguments)
        except WITH_STATUS:
            # A refusal, not a failure.
            return None
        except Exception:
            logger.exception(f"{request.path}: the view {name!r} failed.")
            return None
        return None if isinstance(content, Response) else content

    def call(self, page, method: str, request, arguments) -> str | Response:
        func = page.get(method)
        if func is None:
            raise HTTPError(405, headers={"Allow": ", ".join(page)})
        if Renderer.find(func):
            arguments = {**arguments, "layout_name": None}
        name = page.__metadata__.name
        with embed(request, self.get_url(request, name), as_id(name)):
            if method not in DISPLAYED:
                return func(request, **arguments)
            content = responds.raw(func, request, **arguments)
        resources = responds.find(func).format.resources
        if resources and not isinstance(content, Response):
            needed = request.get(BoundResources, default=None)
            # Without a `ResourceManager`, the format of the page warns.
            if needed is not None:
                needed.update(resources)
        return content

    @abstractmethod
    def render(
            self, request, sections: Sequence[Section], *, context=None
    ) -> str:
        """The content of the page: the menu, and the displayed views.

        A `@renderer` puts no layout here: the page has its own.
        """
