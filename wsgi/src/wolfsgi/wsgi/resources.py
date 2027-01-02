import structlog
from datetime import datetime, timezone
from functools import lru_cache
from http import HTTPStatus
from pathlib import PurePosixPath
from urllib.parse import quote
from html_resources.needed import expand_resources
from html_resources.resources import AnyResource, Resource
from html_resources.store import Repository
from kettu.conditions import evaluate_conditions
from kettu.exceptions import HTTPError
from kettu.headers import ETag, parse_wsgi_path
from wolfsgi.wsgi.nodes import Node
from wolfsgi.wsgi.rendering.needed import BoundResources
from wolfsgi.wsgi.headers import Headers
from wolfsgi.wsgi.response import FileWrapperResponse, Response
from wolfsgi.core.pluggability import Installable


logger = structlog.get_logger("wolfsgi.wsgi.resources")


class ResourceManager(Installable, Node):
    """Serve the files of a repository, under a path.

    There is one for an application, with all its libraries.

    By default, a browser keeps the files but asks each time if they have
    changed: `no-cache` doesn't mean `no-store`.
    """

    def __init__(
            self,
            repository: Repository,
            path: str | PurePosixPath,
            *,
            cache_control: str = "no-cache"
    ):
        self.repository = repository
        # As in the sinks: "static" and "/static" are the same.
        self.path = PurePosixPath("/", path)
        self.cache_control = cache_control
        # `make_tags`, whose results are kept. The URI depends on the host,
        # chosen by the client: with a limit.
        self.get_tags = lru_cache(maxsize=256)(self.make_tags)

    def install(self, application):
        if BoundResources in application.services:
            logger.warning(
                "A ResourceManager is already installed: the pages only get "
                "the resources of the last one. Put all the files in the same "
                "repository.", path=str(self.path))
        application.sinks[self.path] = self
        application.services.register_factory(
            BoundResources, lambda: BoundResources(self))

    def url_for(self, path: str | PurePosixPath, base_uri: str = "") -> str:
        """The URL of a file, like an image."""
        if path not in self.repository:
            raise LookupError(
                f"The ResourceManager doesn't have {str(path)!r}.")
        return f"{self.get_root(base_uri)}/{quote(str(path), safe='/:')}"

    def get_root(self, base_uri: str) -> str:
        """The URL under which the files are, without a slash at the end."""
        return f"{base_uri.rstrip('/')}{self.path}".rstrip("/")

    def make_tags(
            self, resources: tuple[AnyResource, ...], base_uri: str
    ) -> tuple[bytes, bytes]:
        """The tags for the head, and for the end of the body."""
        root = self.get_root(base_uri)
        top = bottom = b""
        for resource in expand_resources(resources):
            # The others are inline, or have their own root.
            if (isinstance(resource, Resource) and not resource.root
                    and resource.path not in self.repository):
                logger.warning(
                    "The ResourceManager doesn't have this resource: it is "
                    "not added to the page.", path=str(resource.path))
                continue
            if resource.bottom:
                bottom += resource.render(root)
            else:
                top += resource.render(root)
        return top, bottom

    def resolve(self, environ):
        try:
            path = parse_wsgi_path(environ["PATH_INFO"])
            info = self.repository.match(path.lstrip("/"))
        except KeyError:
            raise HTTPError(404)

        # Not the size and the date of `info`, read when the file was added: an
        # image or a CSS can be modified without a restart, and the size that
        # is sent must be the one of the file.
        stats = info.filepath.stat()
        # Weak: this is not computed from the content.
        etag = ETag(f"{stats.st_mtime_ns:x}-{stats.st_size:x}", weak=True)
        last_modified = datetime.fromtimestamp(stats.st_mtime, timezone.utc)

        status = evaluate_conditions(
            Headers(environ), environ["REQUEST_METHOD"], etag, last_modified)
        if status == HTTPStatus.PRECONDITION_FAILED:
            # Without the headers below: a cache must not keep it.
            raise HTTPError(status)
        if status == HTTPStatus.NOT_MODIFIED:
            response = Response(status)
        else:
            response = FileWrapperResponse(info.filepath, headers={
                "Content-Length": str(stats.st_size),
                "Content-Type": info.content_type,
            })
        response.headers.etag = etag
        response.headers.last_modified = last_modified
        response.headers.cache_control = self.cache_control
        return response
