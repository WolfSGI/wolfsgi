from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property, partial
from html import escape
from pathlib import PurePosixPath
from wolfsgi.core.middlewares.authorization import is_under
from wolfsgi.core.pluggability import Installable
from wolfsgi.core.request import BaseRequest
from wolfsgi.core.response import BaseResponse
from wolfsgi.openapi.document import describe, merge


# Swagger UI, from a CDN: the hashes refuse any other content.
SWAGGER = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.36.0"
PAGE = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{title}</title>
<link rel="stylesheet" href="{swagger}/swagger-ui.css"
 integrity="sha384-z/AtSaOHGn5MJ5auAHXUypohywlIWLBZo1jeGmhdpVIbCnFhxAH92cwdV41oyINc" crossorigin="anonymous">
</head>
<body>
<div id="docs"></div>
<script src="{swagger}/swagger-ui-bundle.js"
 integrity="sha384-fUpRgC19yPykTqzdrUbdAg8NTiu16NEKf9U12J+IJWCg8/1mEI8f2+PEIz60Wyd+" crossorigin="anonymous"></script>
<script>SwaggerUIBundle({{url: "{url}", dom_id: "#docs"}})</script>
</body>
</html>
"""


def needs_user(path: str, middlewares: Iterable) -> bool:
    """Whether `NoAnonymous` or `Protected` asks for a user under a path."""
    for middleware in middlewares:
        unprotected = getattr(middleware, "unprotected", None)
        protected = getattr(middleware, "protected", None)
        if unprotected is None and protected is None:
            continue  # It is about something else.
        if (is_under(path, protected or frozenset((PurePosixPath("/"),)))
                and not is_under(path, unprotected or frozenset())):
            return True
    return False


@dataclass(kw_only=True)
class OpenAPI(Installable):
    """Serve the description of the views of an application::

        app.use(OpenAPI(title="Heroes", version="1.0", docs="/docs"))

    A mounted application has its own, that knows where it is mounted.
    """
    title: str
    version: str
    path: str = "/openapi.json"
    # Where to show it as a page, if anywhere.
    docs: str | None = None
    # The security schemes, by name. The middlewares tell which paths have one.
    security: dict[str, dict] = field(default_factory=dict)
    # The members to add to the document: info, tags, components...
    members: dict = field(default_factory=dict)

    def install(self, application):
        self.application = application
        router = application.resolver.router

        @router.register(self.path)
        def serve(request: BaseRequest) -> BaseResponse:
            document = self.document
            if request.root_path:
                document = {
                    **document, "servers": [{"url": request.root_path}]}
            return request.response_cls.json(document)

        if self.docs is None:
            return

        @router.register(self.docs)
        def show(request: BaseRequest) -> BaseResponse:
            return request.response_cls.html(PAGE.format(
                title=escape(self.title), swagger=SWAGGER,
                url=request.root_path + self.path))

    @cached_property
    def document(self) -> dict:
        """Made once, when it is first asked for: all the routes are known."""
        return merge(describe(
            self.application.resolver.router,
            {"title": self.title, "version": self.version},
            self.security,
            partial(needs_user, middlewares=self.application.middlewares)),
            self.members)
