from typing import Any
from pydantic import TypeAdapter
from wolfsgi.core.formats import JSON


class Model(JSON):
    """Some JSON of a declared type, whatever the object that the view has::

        @responds(Model, type=HeroOut)
        def show(request) -> Hero:
            ...

    The fields that the type doesn't have are not sent.
    """

    def __init__(self, *, type: Any):
        # Read by the description too.
        self.type = type
        self.adapter = TypeAdapter(type)

    def serialize(self, data):
        return self.adapter.dump_json(
            self.adapter.validate_python(data, from_attributes=True))
