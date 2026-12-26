"""The OpenAPI document of an application, made from its routes.

pydantic makes the JSON schemas, and names them: OpenAPI 3.1 uses those as they
are. What remains is a dict, that follows the specification.
"""
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from http import HTTPStatus
from inspect import Parameter, getdoc, unwrap
from autorouting import RouteGroup, Router
from pydantic import TypeAdapter
from pydantic_core import to_jsonable_python
from wolfsgi.core.decorators import find_answer
from wolfsgi.openapi.inputs import Input


VERSION = "3.1.1"
SCHEMAS = "#/components/schemas/"

# What the matcher of a route tells about its variable, if no view does.
MATCHERS = {
    "digit": {"type": "integer"},
    "uuid": {"type": "string", "format": "uuid"},
}

# The body of an `InvalidRequest`.
INVALID = {
    "type": "object",
    "properties": {
        "status": {"type": "integer"},
        "title": {"type": "string"},
        "detail": {"type": "string"},
        "errors": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "in": {"enum": ["body", "query", "path"]},
                "pointer": {"type": "string"},
                "name": {"type": "string"},
                "detail": {"type": "string"},
            },
            "required": ["in", "detail"],
        }},
    },
}


def merge(base: dict, other: dict) -> dict:
    """`other` prevails. The dicts they both have are merged."""
    merged = {**base, **other}
    for key in base.keys() & other.keys():
        if isinstance(base[key], dict) and isinstance(other[key], dict):
            merged[key] = merge(base[key], other[key])
    return merged


class Operation:
    """What is known of the view of a route."""

    def __init__(self, component: Callable):
        self.view = unwrap(component)
        inputs = getattr(component, "__inputs__", None)
        self.inputs = inputs.by_name if inputs else {}
        told = [
            found.__openapi__ for found in (find_class(component), self.view)
            if hasattr(found, "__openapi__")]
        self.members = {
            name: value for members in told for name, value in members.items()}
        is_hidden = self.members.pop("hidden", False)
        self.responses = self.members.pop("responses", {})
        self.status, self.type, self.content_type = None, None, None
        if answer := find_answer(component):
            self.status = int(answer.status)
            if answer.format is not None:
                self.type = getattr(answer.format, "type", None)
                self.content_type = str(answer.format.content_type)
            self.responses = {**answer.responses, **self.responses}
        # A view that declares nothing is left out.
        self.is_described = not is_hidden and bool(
            told or self.inputs or answer)


def find_class(view: Callable) -> type | None:
    """The one of a method, under its decorators."""
    while view is not None:
        if (instance := getattr(view, "__self__", None)) is not None:
            return type(instance)
        view = getattr(view, "__wrapped__", None)
    return None


def find_operations(
        router: Router) -> Iterator[tuple[RouteGroup, str, Operation]]:
    """Several routes can share a path and a method, OpenAPI can't: only the
    first one is described.
    """
    for group in router.values():
        for method, routes in group.items():
            for route in routes:
                operation = Operation(route.component)
                if operation.is_described:
                    yield group, method, operation
                    break


def name_of(view: Callable) -> str:
    """"add_hero" for a function, "Heroes_GET" for a method."""
    return view.__qualname__.rpartition("<locals>.")[2].replace(".", "_")


class Describer:
    """Describe some operations, that share their schemas."""

    def __init__(self, operations: Iterable[Operation]):
        # All at once: two classes with the same name are told apart, and so
        # are the two sides of a class that reads and writes differently.
        self.schemas, shared = TypeAdapter.json_schemas(
            [
                *(((operation, source.name), "validation",
                   TypeAdapter(source.type_))
                  for operation in operations
                  for source in operation.inputs.values()),
                *(((operation, None), "serialization",
                   TypeAdapter(operation.type))
                  for operation in operations if operation.type is not None),
                *(((operation, status), "serialization", TypeAdapter(model))
                  for operation in operations
                  for status, model in operation.responses.items()
                  if not isinstance(model, (str, dict))),
            ],
            ref_template=SCHEMAS + "{model}")
        self.components = shared.get("$defs", {})

    def schema_of(self, operation: Operation, source: Input) -> dict:
        schema = self.schemas[(operation, source.name), "validation"]
        if source.default in (Parameter.empty, None):
            return schema
        return {**schema, "default": to_jsonable_python(source.default)}

    def in_query(self, operation: Operation, source: Input) -> Iterator[dict]:
        schema = self.schema_of(operation, source)
        if not source.is_model:
            yield {
                "name": source.name, "in": "query",
                "required": source.is_required, "schema": schema}
            return
        # A model is not a parameter: each of its fields is one.
        model = self.components[schema["$ref"].removeprefix(SCHEMAS)]
        for name, field in model["properties"].items():
            yield {
                "name": name, "in": "query",
                "required": name in model.get("required", ()),
                "schema": field}

    def describe(
            self, operation: Operation, group: RouteGroup, method: str
    ) -> dict:
        described = {"operationId": name_of(operation.view)}

        if documentation := getdoc(operation.view):
            summary, _, description = documentation.partition("\n\n")
            described["summary"] = " ".join(summary.split())
            if description:
                described["description"] = description

        variables = group.url.slugs or {}
        parameters = {
            name: {
                "name": name, "in": "path", "required": True,
                "schema": MATCHERS.get(matcher, {"type": "string"})}
            for name, (matcher, _) in variables.items()}

        for name, source in operation.inputs.items():
            match source.find_place(method, variables):
                case "path":
                    parameters[name]["schema"] = self.schema_of(
                        operation, source)
                case "query":
                    for parameter in self.in_query(operation, source):
                        parameters[parameter["name"]] = parameter
                case "body":
                    described["requestBody"] = {
                        "required": source.is_required,
                        "content": {"application/json": {
                            "schema": self.schema_of(operation, source)}}}
        if parameters:
            described["parameters"] = [*parameters.values()]

        described["responses"] = responses = {}
        if operation.status is not None:
            answer = {"description": HTTPStatus(operation.status).phrase}
            if operation.type is not None:
                answer["content"] = {operation.content_type: {
                    "schema": self.schemas[
                        (operation, None), "serialization"]}}
            elif operation.content_type:
                answer["content"] = {operation.content_type: {}}
            responses[str(operation.status)] = answer
        elif not operation.responses:
            responses["200"] = {"description": HTTPStatus.OK.phrase}
        # What wolf answers before the view.
        if any(matcher != "string" for matcher, _ in variables.values()):
            responses["404"] = {
                "description": "A variable of the path is not valid."}
        if "requestBody" in described:
            responses["400"] = {
                "description": "The body is malformed."}
        if operation.inputs:
            responses["422"] = {
                "description": "The request is not valid.",
                "content": {"application/problem+json": {
                    "schema": {"$ref": f"{SCHEMAS}InvalidRequest"}}}}
        for status, content in operation.responses.items():
            answer = responses.setdefault(
                str(status), {"description": HTTPStatus(status).phrase})
            if isinstance(content, str):
                answer["description"] = content
            elif isinstance(content, dict):
                answer.update(content)
            else:
                answer["content"] = {"application/json": {
                    "schema": self.schemas[
                        (operation, status), "serialization"]}}
        return merge(described, operation.members)


def describe(
        router: Router,
        info: dict,
        security: dict[str, dict],
        needs_user: Callable[[str], bool],
) -> dict:
    """The whole document."""
    found = [*find_operations(router)]
    describer = Describer([operation for _, _, operation in found])
    paths, names = {}, Counter()
    for group, method, operation in found:
        described = describer.describe(operation, group, method)
        name = described["operationId"]
        names[name] += 1
        if names[name] > 1:
            # A view can have several routes, but each one its own name.
            described["operationId"] = f"{name}_{names[name]}"
        if security and needs_user(group.url.url):
            # Any of the schemes is enough.
            described["security"] = [{name: []} for name in security]
            described["responses"]["401"] = {
                "description": HTTPStatus(401).phrase}
        paths.setdefault(group.url.url, {})[method.lower()] = described

    return {
        "openapi": VERSION,
        "info": info,
        "paths": paths,
        "components": {
            "schemas": {**describer.components, "InvalidRequest": INVALID},
            "securitySchemes": security},
    }
