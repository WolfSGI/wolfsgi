import warnings
import wrapt
from collections.abc import Callable, Iterator, Mapping
from inspect import Parameter, Signature
from types import NoneType
from typing import Any, NamedTuple, get_args
from kettu.types import HTTPCode
from wolfsgi.core.formats import Format
from wolfsgi.core.request import BaseRequest
from wolfsgi.core.response import BaseResponse


class Dependency(NamedTuple):
    name: str
    type_: Any
    default: Any = Parameter.empty


def find_service_type(annotation: Any) -> Any:
    """The service of 'User | None' is 'User': None is for the default."""
    types = get_args(annotation)
    if len(types) == 2 and NoneType in types:
        return types[types[0] is NoneType]
    return annotation


def find_dependencies(signature: Signature) -> Iterator[Dependency]:
    """The parameters that can be services: the ones with an annotation."""
    for name, parameter in signature.parameters.items():
        if parameter.kind is Parameter.POSITIONAL_ONLY:
            raise TypeError(f"Parameter {name!r} can't be given by name.")
        if parameter.kind in (Parameter.VAR_POSITIONAL, Parameter.VAR_KEYWORD):
            continue
        if parameter.annotation is not Parameter.empty:
            yield Dependency(
                name,
                find_service_type(parameter.annotation),
                parameter.default
            )


def ondemand(func: Callable) -> Callable:
    """Call a function with the services it asks for.

    A parameter is, in this order: the named argument that was given, such as
    a route variable; the service of its type; its default value. The
    positional arguments are ignored: the request is a service too, asked for
    with its annotation.
    """
    # The annotations are strings with `from __future__ import annotations`.
    signature = Signature.from_callable(func, eval_str=True)
    dependencies = tuple(find_dependencies(signature))
    parameters = frozenset(signature.parameters)
    takes_everything = any(
        parameter.kind is Parameter.VAR_KEYWORD
        for parameter in signature.parameters.values())

    @wrapt.decorator
    def dispatch(wrapped, instance, args, kwargs):
        request: BaseRequest = args[0]
        arguments = kwargs if takes_everything else {
            name: value for name, value in kwargs.items()
            if name in parameters
        }
        for name, type_, default in dependencies:
            if name in arguments:
                continue
            if default is Parameter.empty:
                arguments[name] = request.get(type_)
            else:
                arguments[name] = request.get(type_, default=default)
        return wrapped(**arguments)

    return dispatch(func)


class responds:
    """Write what a view returns, in a format::

        @responds(formats.CSV, columns=("name", "age"))
        def heroes(request):
            return [{"name": "Ana", "age": 3}]

    The view returns some data, sent with this `status`. A `Response` is left
    untouched: this is how a view chooses another status.

    Without a format, the view returns None, and the response has no body::

        @responds(None, status=204)
        def delete_hero(request) -> None:
            ...

    The options are those of the format. The `responses` are the other answers
    of the view, by status: they are only a description.
    """

    def __init__(
            self,
            format: type[Format] | None, /, *,
            status: HTTPCode = 200,
            responses: Mapping[int, Any] | None = None,
            **options):
        if format is not None:
            self.format = format(**options)
        elif options:
            raise TypeError(
                f"Without a format, there is no option {', '.join(options)}.")
        else:
            self.format = None
        self.status = status
        self.responses = responses or {}

    def __call__(self, view: Callable) -> Callable:
        if responds.find(view):
            warnings.warn(
                "This view already has a @responds: this one is ignored.",
                stacklevel=2)
        return wrapt.FunctionWrapper(view, self.get_wrapper(view))

    def get_wrapper(self, view: Callable) -> Callable:
        return self.answering

    def answering(self, wrapped, instance, args, kwargs) -> BaseResponse:
        return self.make(args[0], wrapped(*args, **kwargs))

    def make(self, request: BaseRequest, content: Any) -> BaseResponse:
        if isinstance(content, BaseResponse):
            return content
        if self.format is None:
            if content is not None:
                raise TypeError(f"Unable to render type: {type(content)}.")
            return request.response_cls(self.status)
        response = request.response_cls(
            self.status, self.format.render(request, content))
        response.headers.content_type = self.format.content_type
        return response

    @staticmethod
    def raw(view: Callable, *args, **kwargs) -> Any:
        """Call a view without its outermost decorator, whatever it is.

        If this is `@responds`, this gives its content.
        """
        return view.__wrapped__(*args, **kwargs)

    @staticmethod
    def find(
            view: Callable,
            format: type[Format] | None = None, /, *,
            outermost: bool = False) -> "responds | None":
        """The `@responds` of a view, even under other decorators, or None.

        With a format, only if it has this one. With `outermost`, only if there
        is no other decorator above it.
        """
        while view is not None:
            # The wrapper of `FunctionWrapper` is a method of its `responds`.
            wrapper = getattr(view, "_self_wrapper", None)
            found = getattr(wrapper, "__self__", None)
            if isinstance(found, responds) and (
                    format is None or isinstance(found.format, format)):
                return found
            if outermost:
                return None
            view = getattr(view, "__wrapped__", None)
        return None
