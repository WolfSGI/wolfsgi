"""What a view receives from the client, found in its signature.

- A value (`int`, `str`, `date`, an `Enum`, a list of them...) is a variable of
  the route if it has one of this name, a parameter of the query otherwise.
- A model of pydantic is the body, or the whole query for a method that has no
  body.
- Everything else is a service, that `ondemand` gives as usual.
"""
import wrapt
from collections.abc import Callable, Iterator
from datetime import date, time, timedelta
from decimal import Decimal
from enum import Enum
from inspect import Parameter, Signature, iscoroutinefunction
from types import NoneType, UnionType
from typing import (
    Annotated, Any, Literal, NotRequired, TypeAliasType, TypedDict, Union,
    get_args, get_origin)
from uuid import UUID
from kettu.datastructures import Data
from kettu.headers import Query
from pydantic import BaseModel, TypeAdapter, ValidationError
from wolfsgi.core.request import BaseRequest
from wolfsgi.openapi.errors import InvalidRequest


# What the text of a URL can be. `datetime` is a `date`, `bool` is an `int`.
VALUES = (str, int, float, Decimal, date, time, timedelta, UUID, Enum)

# Their models are read from the query.
WITHOUT_BODY = frozenset(("GET", "HEAD", "DELETE"))


def find_types(annotation: Any) -> Iterator[Any]:
    """`list[Hero] | None` is made of `Hero`."""
    origin = get_origin(annotation)
    if isinstance(annotation, TypeAliasType):
        yield from find_types(annotation.__value__)
    elif origin is Annotated:
        yield from find_types(get_args(annotation)[0])
    elif origin is Literal:
        yield from map(type, get_args(annotation))
    elif origin in (Union, UnionType, list, set, tuple):
        for argument in get_args(annotation):
            if argument not in (NoneType, ...):
                yield from find_types(argument)
    else:
        yield annotation


def is_made_of(annotation: Any, classes: type | tuple[type, ...]) -> bool:
    return all(
        isinstance(found, type) and issubclass(found, classes)
        for found in find_types(annotation))


def accepts_list(schema: dict) -> bool:
    """`list[str]` and `list[str] | None` are given all the values."""
    return schema.get("type") == "array" or any(
        map(accepts_list, schema.get("anyOf", ())))


class Input:
    """A parameter of a view that comes from the client."""

    def __init__(self, parameter: Parameter, is_model: bool):
        self.name = parameter.name
        self.type_ = parameter.annotation
        self.default = parameter.default
        self.is_required = parameter.default is Parameter.empty
        self.is_model = is_model
        schema = TypeAdapter(self.type_).json_schema()
        fields = schema.get("properties", {}) if is_model else {
            self.name: schema}
        # The parameters of a query that can be repeated.
        self.lists = frozenset(
            name for name, field in fields.items() if accepts_list(field))

    def find_place(self, method: str, variables: dict) -> str:
        if self.is_model:
            return "query" if method in WITHOUT_BODY else "body"
        return "path" if self.name in variables else "query"

    def read_query(self, query: Query) -> Any:
        def value_of(name):
            return (
                query.getlist(name) if name in self.lists
                else query.get(name))

        if self.is_model:
            return {name: value_of(name) for name in query}
        return value_of(self.name)


def find_inputs(signature: Signature) -> dict[str, Input]:
    inputs = {}
    for name, parameter in signature.parameters.items():
        if parameter.annotation is Parameter.empty:
            continue
        is_model = is_made_of(parameter.annotation, BaseModel)
        if is_model or is_made_of(parameter.annotation, VALUES):
            inputs[name] = Input(parameter, is_model)
    return inputs


class Inputs:
    """What a view receives from the client."""

    def __init__(self, view: Callable):
        signature = Signature.from_callable(view, eval_str=True)
        self.by_name = find_inputs(signature)
        self.has_model = any(
            source.is_model for source in self.by_name.values())

        # A single validation gives all the errors at once.
        self.receives = TypeAdapter(TypedDict("Inputs", {
            source.name: (
                source.type_ if source.is_required
                else NotRequired[source.type_])
            for source in self.by_name.values()}))

        # A missing one: neither the view nor the services have to know.
        self.defaults = {
            source.name: source.default
            for source in self.by_name.values() if not source.is_required}

    def need_body(self, request: BaseRequest) -> bool:
        return self.has_model and request.method not in WITHOUT_BODY

    def read(
            self, request: BaseRequest, data: Data | None) -> dict[str, Any]:
        """The validated arguments. A missing one has the default value."""
        places, values = {}, {}
        for name, source in self.by_name.items():
            place = source.find_place(request.method, request.params)
            places[name] = place
            if place == "path":
                values[name] = request.params[name]
            elif place == "body":
                if data.json is not None:
                    values[name] = data.json
            elif source.is_model or name in request.query:
                values[name] = source.read_query(request.query)
        try:
            return self.defaults | self.receives.validate_python(values)
        except ValidationError as error:
            raise InvalidRequest.from_pydantic(error, places) from error


def validated(func: Callable) -> Callable:
    """Give a view what the client sends, once validated::

        @validated
        def list_heroes(request, limit: int = 20): ...

    With services, it goes above the `ondemand` of wolf, that leaves alone the
    arguments that are given::

        @validated
        @ondemand
        def add_hero(new: NewHero, sqlsession: Session): ...
    """
    inputs = Inputs(func)
    if not inputs.by_name:
        return func

    def with_inputs(wrapped, instance, args, kwargs):
        request = args[0]
        data = request.data if inputs.need_body(request) else None
        return wrapped(*args, **{**kwargs, **inputs.read(request, data)})

    async def async_with_inputs(wrapped, instance, args, kwargs):
        request = args[0]
        data = (
            await request.load_data() if inputs.need_body(request) else None)
        return await wrapped(
            *args, **{**kwargs, **inputs.read(request, data)})

    view = wrapt.decorator(
        async_with_inputs if iscoroutinefunction(func) else with_inputs)(func)
    view.__inputs__ = inputs
    return view
