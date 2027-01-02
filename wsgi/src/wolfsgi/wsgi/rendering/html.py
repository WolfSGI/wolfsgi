import structlog
from typing import Sequence
from wolfsgi.core import response
from wolfsgi.core.formats import Format
from wolfsgi.wsgi.rendering.needed import BoundResources
from wolfsgi.wsgi.rendering.ui import UI
from html_resources.resources import Resource


logger = structlog.get_logger("wolfsgi.wsgi.rendering.html")


class HTML(Format):
    """A page, with the resources that it needs."""

    content_type = response.HTML

    def __init__(self, *, resources: Sequence[Resource] | None = None):
        self.resources = resources

    def serialize(self, data: str) -> str:
        if not isinstance(data, str):
            raise TypeError(f"Unable to render type: {type(data)}.")
        return data

    def render(self, request, data: str) -> str | bytes:
        """The page with its resources: their URLs depend on the request."""
        page = self.serialize(data)
        needed_resources = request.get(BoundResources, default=None)
        ui = request.get(UI, default=None)
        if needed_resources is None:
            if self.resources or (ui is not None and ui.resources):
                logger.warning(
                    "The resources are not added to the page: "
                    "no ResourceManager is installed.")
            return page

        if ui is not None and ui.resources:
            needed_resources.precede(ui.resources)
        if self.resources:
            needed_resources.update(self.resources)
        if needed_resources:
            # The URI is computed: only if there is something to add.
            return needed_resources.apply(page, request.application_uri)
        return page
