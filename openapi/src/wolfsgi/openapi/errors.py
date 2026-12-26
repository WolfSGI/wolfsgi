import orjson
from kettu.exceptions import HTTPError
from pydantic import ValidationError


def pointer(path) -> str:
    """A JSON pointer, as a fragment (RFC 6901): "#/address/city"."""
    return "#" + "".join(
        "/" + str(key).replace("~", "~0").replace("/", "~1") for key in path)


class InvalidRequest(HTTPError):
    """What the client sent is not what the view declares: a 422.

    It is not the `ValidationError` of pydantic, which the code of the
    application can raise too: that one stays a 500.

    Its body is already in `application/problem+json`, with all the errors. A
    handler registered in `app.errors` can use `errors` to say it otherwise.
    """

    def __init__(self, errors: list[dict]):
        self.errors = errors
        problem = {
            "status": 422, "title": "Unprocessable Content",
            "detail": "The request is not valid.", "errors": errors}
        super().__init__(
            422, orjson.dumps(problem),
            {"Content-Type": "application/problem+json"})

    @classmethod
    def from_pydantic(
            cls, error: ValidationError, places: dict[str, str]
    ) -> "InvalidRequest":
        """Tell where each error is, from the place of each parameter.

        The value is not repeated: it could be a password.
        """
        errors = []
        for found in error.errors(
                include_url=False, include_input=False, include_context=False):
            name, *path = found["loc"]
            where = {"in": places[name]}
            if places[name] == "body":
                where["pointer"] = pointer(path)
            else:
                # With a model for the query, the parameter is its field.
                where["name"] = path[0] if path else name
            errors.append({**where, "detail": found["msg"]})
        return cls(errors)
