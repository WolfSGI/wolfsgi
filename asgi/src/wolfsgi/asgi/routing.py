"""The routes of wolf. Only the views change: all of them are awaited.

`RouteResolver.resolve` is the one of wolf, unchanged. It returns what the view
returns: here, a coroutine that the application awaits.
"""
from dataclasses import dataclass, field
from wolfsgi.core.resolvers import routing
from wolfsgi.asgi.threads import as_async


class Router(routing.Router):

    def register(self, path, methods=None, pipeline=None, **options):
        return super().register(
            path, methods, (*(pipeline or ()), as_async), **options)


@dataclass(kw_only=True, repr=False)
class RouteResolver(routing.RouteResolver):

    router: Router = field(default_factory=Router)
