"""The traject of wolf, with factories and views that are awaited.

As the views, an `async def` factory runs in the event loop, and a `def` one in
a thread.
"""
from dataclasses import dataclass, field
from kettu.exceptions import HTTPError
from wolfsgi.core.application import BaseApplication
from wolfsgi.core.resolvers import Located, traject
from wolfsgi.core.resolvers.traject import ContextNotFound
from wolfsgi.core.resolvers.typed_router import TypedRouter
from wolfsgi.asgi.routing import Router
from wolfsgi.asgi.threads import as_async


class AwaitedRouter(TypedRouter):
    """What is registered is awaited, and so is what comes from a merge."""

    def __init__(self):
        super().__init__()
        self.default_factory = Router

    def register(self, root, path, methods=None, pipeline=None, **options):
        return super().register(
            root, path, methods, (*(pipeline or ()), as_async), **options)

    def __ror__(self, other):
        if not isinstance(other, TypedRouter):
            return NotImplemented
        new = self.__class__()
        new |= other
        new |= self
        return new


class ViewRegistry(AwaitedRouter, traject.ViewRegistry):
    """The views of the contexts. `call` returns a coroutine.

    The `TraversingResolver` of wolf can use it too.
    """


class ContextRegistry(AwaitedRouter, traject.ContextRegistry):
    """The factories of the contexts."""

    async def resolve(self, root, path, method, request, partial=None):
        while step := self.find_step(root, path, method, request):
            found, stub, path = step
            obj = await found.component(request, root, **found.params)
            if obj is None:
                raise ContextNotFound(stub)
            root = Located(obj, parent=root, path=stub)
            if not path:
                return root, ""
        if partial:
            return root, path
        raise ContextNotFound(path)


@dataclass(kw_only=True, repr=False)
class TrajectResolver(traject.TrajectResolver):

    contexts: ContextRegistry = field(default_factory=ContextRegistry)
    views: ViewRegistry = field(default_factory=ViewRegistry)

    async def resolve(self, request):
        app = request.get(BaseApplication)
        try:
            leaf, view_path = await self.contexts.resolve(
                app, request.path, "GET", request, partial=True)
        except ContextNotFound as exc:
            raise HTTPError(404) from exc

        return await self.views.call(request, leaf, view_path)
