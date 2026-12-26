from collections.abc import Callable
from inspect import unwrap
from typing import Any


def openapi(**members: Any) -> Callable:
    """Describe what the code of a view doesn't tell::

        @openapi(tags=["heroes"])
        class Heroes(APIView):

            @openapi(deprecated=True)
            def GET(self): ...

    The members are those of an operation, as OpenAPI names them. Those of a
    class are for all its methods, and each method can replace some of them.

    With `hidden=True`, the view is left out of the description.
    """
    def annotate(view):
        # On the function itself, under all its decorators.
        unwrap(view).__openapi__ = members
        return view

    return annotate
