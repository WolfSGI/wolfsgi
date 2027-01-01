import typing as t
from collections import ChainMap
from signature_registries import TypedValue
from wolfsgi.core.abc.request import RequestProtocol
from wolfsgi.core.abc.response import ResponseProtocol
from wolfsgi.core.pipeline import Wrapper, chain_wrap
from .routing import (
    HTTPMethods, RouteGroup, Router, get_endpoints, routing_error)


def requirement_values(request: RequestProtocol) -> t.Mapping[str, t.Any]:
    """What the requirements of the views and the factories receive.

    What a factory adds to `request.extra` is seen by the next ones.
    """
    return ChainMap({'request': request}, request.extra)


class ViewRegistry(TypedValue[t.Any, Router]):
    """The views of the contexts, by class."""

    router_class: type[Router] = Router

    def __missing__(self, root: type[t.Any]) -> Router:
        router = self[root] = self.router_class()
        return router

    def add(
            self,
            root: t.Type[t.Any],
            path: str,
            method: str,
            factory: t.Callable,
            **kwargs
    ):
        return self[root].add(path, method, factory, **kwargs)

    def register(
        self,
        root: t.Type,
        path: str,
        methods: HTTPMethods | None = None,
        pipeline: t.Sequence[Wrapper] | None = None,
        **kwargs,
    ):
        def routing(value: t.Any):
            for endpoint, verbs in get_endpoints(value, methods):
                if pipeline:
                    endpoint = chain_wrap(pipeline, endpoint)
                for verb in verbs:
                    self.add(root, path, verb, endpoint, **kwargs)
            return value

        return routing

    def match(
            self,
            context: t.Any,
            path: str,
            method: str,
            extra: dict | None = None
    ):
        for router in self.lookup(context.__class__):
            matched = router.get(path, method, extra=extra)
            if matched is not None:
                return matched

    def get_groups(
            self, context: t.Any, path: str) -> t.Iterator[RouteGroup | None]:
        """What each router tried by `match` has for a path."""
        for router in self.lookup(context.__class__):
            yield router.get_group(path)

    def route_for(self, context: t.Any, name: str, /, **params):
        for router in self.lookup(context.__class__):
            path = router.path_for(name, **params)
            if path is not None:
                return path

    def call(
            self, request: RequestProtocol, context: t.Any, path: str
    ) -> ResponseProtocol:
        """Answer with the view of a context, for what remains of the path."""
        if not path.startswith('/'):
            path = f'/{path}'

        extra = requirement_values(request)
        view = self.match(context, path, request.method, extra=extra)
        if view is None:
            groups = self.get_groups(context, path)
            raise routing_error(groups, request.method, extra)

        request.params.update(view.params)
        request.route = view
        return view.component(request, context=context)

    def __ior__(self, other: "ViewRegistry"):
        for cls, router in other.items():
            # A missing router is created: `other` keeps its own.
            self[cls] |= router
        return self

    def __or__(self, other: "ViewRegistry"):
        new = self.__class__()
        new |= self
        new |= other
        return new


__all__ = ["ViewRegistry", "requirement_values"]
