"""The types of an API: what its views receive, what they answer.

This only needs `wolfsgi.core`: it works with `wolfsgi.wsgi` and
`wolfsgi.asgi`.
"""
from wolfsgi.openapi.annotations import openapi
from wolfsgi.openapi.component import OpenAPI
from wolfsgi.openapi.errors import InvalidRequest
from wolfsgi.openapi.formats import Model
from wolfsgi.openapi.inputs import validated


__all__ = ["InvalidRequest", "Model", "OpenAPI", "openapi", "validated"]
