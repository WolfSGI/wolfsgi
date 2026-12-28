"""Conditions on the request, for the routes, the slots and the actions."""
from prejudice.errors import ConstraintError


class When:
    """Some functions that receive the request, and must all accept it.

    It is a requirement of a route, or a condition of a slot or an action::

        @route("/cousers", requirements={"request": When(is_owner)})
        @ui.slots.register(..., name="cousers", conditions=(When(is_owner),))

    With `@ondemand`, a function receives services instead, like the `User`.

    With an `error`, such as `HTTPError(403)`, a route tells why it refuses.

    Two of them are equal if their functions are: this is how two identical
    routes are refused. A condition with a parameter is thus a frozen
    dataclass with a `__call__`, not a function made by another one.
    """

    def __init__(self, *rules, error=None):
        self.rules = rules
        self.error = error

    def __eq__(self, other):
        return isinstance(other, When) and self.rules == other.rules

    def __hash__(self):
        return hash(self.rules)

    def matches(self, request) -> bool:
        return all(rule(request) for rule in self.rules)

    def __call__(self, request, *args, **kwargs):
        if not self.matches(request):
            raise ConstraintError("The request is refused.")
