"""The traject of wolf, with factories and views that are awaited.

As the views, an `async def` factory runs in the event loop, and a `def` one in
a thread.
"""
from dataclasses import dataclass, field
from trailway import Located, NotFound
from kettu.exceptions import HTTPError
from wolfsgi.core.application import BaseApplication
from wolfsgi.core.resolvers import traject
from wolfsgi.asgi.routing import Router
from wolfsgi.asgi.threads import as_async


class ViewRegistry(traject.ViewRegistry):
    """The views of the contexts. `call` returns a coroutine.

    The `TraversingResolver` of wolf can use it too.
    """

    router_class = Router

    def register(self, root, path, methods=None, pipeline=None, **options):
        return super().register(
            root, path, methods, (*(pipeline or ()), as_async), **options)

    def __ror__(self, other):
        # The one of wolf, on the left.
        return self.__class__() | other | self


class ContextRegistry(traject.ContextRegistry):
    """The factories of the contexts."""

    router_class = Router

    def register(self, root, path, pipeline=None, **options):
        return super().register(
            root, path, (*(pipeline or ()), as_async), **options)

    def __ror__(self, other):
        # The one of wolf, on the left.
        return self.__class__() | other | self

    async def resolve(
            self, start, path, source=None, extra=None, partial=False):
        while step := self.find_step(start, path, extra):
            factory, variables, stub, path = step
            found = await factory(source, start, **variables)
            if found is None:
                raise NotFound(stub)
            start = Located(found, parent=start, path=stub)
            if not path:
                return start, ""
        if partial:
            return start, path
        raise NotFound(path)


@dataclass(kw_only=True, repr=False)
class TrajectResolver(traject.TrajectResolver):

    contexts: ContextRegistry = field(default_factory=ContextRegistry)
    views: ViewRegistry = field(default_factory=ViewRegistry)

    async def resolve(self, request):
        app = request.get(BaseApplication)
        try:
            leaf, view_path = await self.contexts.resolve(
                app, request.path, request,
                extra=traject.requirement_values(request), partial=True)
        except NotFound as exc:
            raise HTTPError(404) from exc

        return await self.views.call(request, leaf, view_path)
