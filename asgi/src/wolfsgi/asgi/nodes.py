"""Several applications in one, each one under its own path."""
from wolfsgi.core.mounts import BaseMapping
from wolfsgi.asgi.lifespan import Lifespan, serve_lifespan
from wolfsgi.asgi.request import Request, normalize_path, split_root
from wolfsgi.asgi.response import Response
from wolfsgi.asgi.types import ASGICallable, Receive, Scope, Send
from wolfsgi.asgi.websocket import send_answer


class Mapping(BaseMapping[ASGICallable]):
    """The one of wolf, for ASGI applications: those of any framework.

    As the norm asks, a mounted application receives the whole path, and where
    it is mounted in the `root_path`::

        mapping = Mapping({"/shop": shop})
        # /shop/cart: the path is "/shop/cart", the root_path is "/shop".

    The lifespan of the server is given to all of them. Those added later are
    not told about it.
    """

    def __init__(self, *args, **kwargs):
        # Those that are started, by the id of their application.
        self.lifespans: dict[int, Lifespan] = {}
        super().__init__(*args, **kwargs)

    def find(self, scope: Scope) -> tuple[ASGICallable, Scope] | None:
        """The application of a path, if any, and the scope to give to it."""
        root, path = split_root(scope)
        # The application under "/" would see "/admin" in "//admin", if it was
        # not found here.
        normalized = normalize_path(path)
        found = [
            mount for mount in self.data
            if mount == "/" or f"{normalized}/".startswith(f"{mount}/")]
        if not found:
            return None
        mount = max(found, key=len)
        app = self.data[mount]
        prefix = mount.removesuffix("/")
        if not path.startswith(prefix):
            path = normalized
        scope = {
            **scope,
            "path": root + path,
            "root_path": root + prefix}
        if (lifespan := self.lifespans.get(id(app))) is not None:
            scope["state"] = lifespan.state.copy()
        return app, scope

    async def start(self, scope: Scope) -> None:
        """Start them, one after the other."""
        for app in self.data.values():
            if id(app) not in self.lifespans:  # It can have several paths.
                lifespan = Lifespan(app, scope)
                if await lifespan.start():
                    self.lifespans[id(app)] = lifespan

    async def stop(self) -> None:
        """Stop those that are started, the last one first."""
        while self.lifespans:
            _, lifespan = self.lifespans.popitem()
            await lifespan.stop()

    async def __call__(
            self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            return await serve_lifespan(
                receive, send, lambda: self.start(scope), self.stop)

        if (found := self.find(scope)) is None:
            request = Request(scope, receive)
            return await send_answer(
                Response.error(404), request, receive, send)
        app, scope = found
        await app(scope, receive, send)
