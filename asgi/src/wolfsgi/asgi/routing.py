"""The routes of wolf. Only the views change: all of them are awaited.

`RouteResolver.resolve` is the one of wolf, unchanged. It returns what the view
returns: here, a coroutine that the application awaits.
"""
from dataclasses import dataclass, field
from autorouting import Router as BaseRouter
from wolfsgi.core.pipeline import chain_wrap
from wolfsgi.core.resolvers import routing
from wolfsgi.asgi.threads import as_async


def awaited(router: BaseRouter) -> "Router":
    """The routes of a router of wolf, whose components are not awaited."""
    if isinstance(router, Router):
        return router
    new = Router()
    for path, group in router.items():
        for method, routes in group.items():
            for route in routes:
                new.add(
                    path, method, chain_wrap((as_async,), route.component),
                    name=group.name, requirements=route.requirements,
                    priority=route.priority)
    return new


class Router(routing.Router):
    """The one of wolf can be merged with it, on either side."""

    def register(self, path, methods=None, pipeline=None, **options):
        return super().register(
            path, methods, (*(pipeline or ()), as_async), **options)

    def __or__(self, other):
        if isinstance(other, BaseRouter):
            other = awaited(other)
        return super().__or__(other)

    def __ror__(self, other):
        if isinstance(other, BaseRouter):
            return awaited(other) | self
        return NotImplemented

    def __ior__(self, other):
        if isinstance(other, BaseRouter):
            other = awaited(other)
        return super().__ior__(other)


@dataclass(kw_only=True, repr=False)
class RouteResolver(routing.RouteResolver):

    router: Router = field(default_factory=Router)
