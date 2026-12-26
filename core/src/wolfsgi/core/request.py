import svcs
import typing as t
from collections.abc import Mapping
from svcs.exceptions import ServiceNotFoundError
from autorouting import MatchedRoute
from kettu.datastructures import Data
from kettu.headers import ContentType, Cookies, Query
from wolfsgi.core.abc.request import RequestProtocol
from wolfsgi.core.parsers import BodyParser, parser
from wolfsgi.core.resolvers import Extra, Params, URIResolver
from wolfsgi.core.response import BaseResponse


T = t.TypeVar("T")

NONE_PROVIDED = object()


class BaseRequest(RequestProtocol[Mapping]):
    """What a client asks, and the services to answer it.

    Each kind of server has its own, that reads what the server gives.
    """

    response_cls: type[BaseResponse]
    body_parser: BodyParser = parser

    services: svcs.Container | None
    route: MatchedRoute | None
    params: Params
    extra: Extra

    def __init__(self, environ: Mapping):
        self.environ = environ
        self.services = None
        self.route = None  # Set by the resolver.
        self.params = Params()
        self.extra = Extra()

    def get(self, cls: type[T], *, default: t.Any = NONE_PROVIDED) -> t.Any:
        if self.services is None:
            raise RuntimeError(
                "The services are only available while the request is bound "
                "to a registry.")
        try:
            return self.services.get(cls)
        except ServiceNotFoundError:
            if default is NONE_PROVIDED:
                raise
            return default

    @property
    def domain(self) -> str:
        return self.host[0]

    @property
    def cookies(self) -> Cookies | None:
        return self.headers.cookies

    @property
    def content_type(self) -> ContentType | None:
        return self.headers.content_type

    def url_for(self, /, *args, **kwargs) -> str:
        """The whole URL of a view: see the `path_for` of the resolver."""
        path = self.get(URIResolver).path_for(*args, **kwargs)
        if path is None:
            raise LookupError(f"No URL found for {args!r}.")
        return f"{self.application_uri}{path}"


def get_current_request(svcs_container: svcs.Container) -> BaseRequest:
    request = getattr(svcs_container, "request", None)
    if request is None:
        # This container was not created by a request.
        raise ServiceNotFoundError(BaseRequest)
    return request


def get_matched_route(svcs_container: svcs.Container) -> MatchedRoute:
    route = svcs_container.get(BaseRequest).route
    if route is None:
        # The request has not been resolved yet.
        raise ServiceNotFoundError(MatchedRoute)
    return route


# What can be obtained from any request, with `request.get`. These factories
# are registered once in a registry. What they return belongs to the container
# of each request, which gives them the current one.
REQUEST_SERVICES = {
    BaseRequest: get_current_request,
    Cookies: lambda svcs_container: svcs_container.get(BaseRequest).cookies,
    Query: lambda svcs_container: svcs_container.get(BaseRequest).query,
    Data: lambda svcs_container: svcs_container.get(BaseRequest).data,
    MatchedRoute: get_matched_route,
    Params: lambda svcs_container: svcs_container.get(BaseRequest).params,
    Extra: lambda svcs_container: svcs_container.get(BaseRequest).extra,
}


def register_request_services(
        registry: svcs.Registry, request_type: type[BaseRequest]) -> None:
    """What any request can give: itself, its cookies, its `Data`...

    A view asks for the request of its server, a service for any of them.
    """
    services = {**REQUEST_SERVICES, request_type: get_current_request}
    for service, factory in services.items():
        if service not in registry:
            registry.register_factory(service, factory)
