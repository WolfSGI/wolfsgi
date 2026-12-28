import typing as t
from collections import ChainMap
from dataclasses import dataclass, field
from trailway import Located, NotFound, Trail
from kettu.exceptions import HTTPError
from wolfsgi.core.abc.request import RequestProtocol
from wolfsgi.core.abc.response import ResponseProtocol
from wolfsgi.core.application import BaseApplication
from wolfsgi.core.pipeline import Wrapper, chain_wrap
from . import URIResolver, located_path
from .routing import routing_error
from .typed_router import TypedRouter


def requirement_values(request: RequestProtocol) -> t.Mapping[str, t.Any]:
    """What the requirements of the views and the factories receive.

    What a factory adds to `request.extra` is seen by the next ones.
    """
    return ChainMap({'request': request}, request.extra)


class ViewRegistry(TypedRouter):
    """The views of the contexts, by class."""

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


class ContextRegistry(Trail):
    """The factories of the contexts, by the class they start from."""

    def register(
            self,
            root: type[t.Any],
            path: str,
            pipeline: t.Sequence[Wrapper] | None = None,
            **options
    ):
        def registration(factory: t.Callable):
            endpoint = chain_wrap(pipeline or (), factory)
            self.add(root, path, endpoint, **options)
            return factory
        return registration


class PathFragment(str):

    def __new__(cls, value: str):
        return super().__new__(cls, str(value).strip('/'))

    def __truediv__(self, other: str):
        if not other or other == '/':
            return self
        return PathFragment('/'.join((self, other.lstrip('/'))))


@dataclass(kw_only=True, repr=False)
class TrajectResolver(URIResolver):

    contexts: ContextRegistry = field(default_factory=ContextRegistry)
    views: ViewRegistry = field(default_factory=ViewRegistry)

    def resolve(self, request):
        app = request.get(BaseApplication)
        try:
            leaf, view_path = self.contexts.resolve(
                app, request.path, request,
                extra=requirement_values(request), partial=True
            )
        except NotFound as exc:
            raise HTTPError(404) from exc

        return self.views.call(request, leaf, view_path)

    def path_for(
            self,
            source: object,
            name: str,
            /,
            target: object | None = None,
            parent: object | None = None,
            **namespace
    ) -> str:
        """The URL of a view of the target, or of the source without a target.

        The variables are those of the contexts, from the source to the
        target, then those of the view. The others are put in the query.

        A target of the same class as the source is a sibling: the variables
        start from their parent. If it was located, it has its own path.

        The parent tells where the target is, when this is not enough: a
        folder can be next to the source, or inside it. The variables then
        start from this parent, which is either located or the root.
        """
        if parent is not None:
            if target is None:
                raise TypeError("A parent is the one of a target: give both.")
            start = parent
        elif target is None or target is source:
            target = start = source
        elif target.__class__ is not source.__class__:
            start = source
        elif type(target) is Located:
            start = target
        elif type(source) is Located:
            start = source.__parent__
        else:
            raise LookupError(
                f"No path found: {source!r} and {target!r} are not located.")

        root_path = PathFragment(located_path(start))
        factory_path = ''
        if parent is not None or start is not target:
            route = self.contexts.get_route(
                target.__class__, start.__class__)
            factory_path, namespace = route.resolve(namespace, qstring=False)

        view_path = self.views.route_for(target, name, **namespace)
        if view_path is None:
            raise LookupError(
                f"No view is named {name!r} for {target.__class__!r}.")
        return '/' + (root_path / factory_path / view_path)

    def __or__(self, other: "TrajectResolver") -> "TrajectResolver":
        if not isinstance(other, TrajectResolver):
            return NotImplemented
        return self.__class__(
            contexts=self.contexts | other.contexts,
            views=self.views | other.views
        )

    def __ior__(self, other: "TrajectResolver") -> "TrajectResolver":
        if not isinstance(other, TrajectResolver):
            return NotImplemented
        # New ones: the current registries may be shared.
        self.contexts, self.views = (
            self.contexts | other.contexts, self.views | other.views)
        return self


__all__ = [
    "ViewRegistry",
    "ContextRegistry",
    "TrajectResolver",
]
