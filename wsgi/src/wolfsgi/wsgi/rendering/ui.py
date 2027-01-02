import ast
from dataclasses import dataclass, field
from typing import Any, NamedTuple
from beartype import beartype
from chameleon_rs.codegen import template
from chameleon_rs.astutil import Symbol
from signature_registries import TypedRegistry, Registry
from html_resources.needed import NeededResources
from wolfsgi.core.abc.request import RequestProtocol
from wolfsgi.core.pluggability import Installable
from wolfsgi.wsgi.rendering.slot_views import slot_views
from wolfsgi.wsgi.rendering.needed import BoundResources
from wolfsgi.wsgi.rendering.templates import Templates, EXPRESSION_TYPES


class SlotRegistry(TypedRegistry):
    @beartype
    class Types(NamedTuple):
        request: type[RequestProtocol] = RequestProtocol
        view: type = Any
        context: type = Any


class SubSlotRegistry(TypedRegistry):
    @beartype
    class Types(NamedTuple):
        request: type[RequestProtocol] = RequestProtocol
        manager: type = Any
        view: type = Any
        context: type = Any


class LayoutRegistry(TypedRegistry):
    @beartype
    class Types(NamedTuple):
        request: type[RequestProtocol] = RequestProtocol
        view: type = Any
        context: type = Any


class SlotItem:
    """An item, whose request knows the name while it is called.

    It has the attributes of the item. The proxy of `wrapt` would be three
    times slower to create, for each item of each page.
    """
    __slots__ = ("_item", "_request", "_path")

    def __init__(self, item, request, path: tuple[str, str]):
        self._item = item
        self._request = request
        self._path = path

    def __getattr__(self, name):
        return getattr(self._item, name)

    def __call__(self, *args, **kwargs):
        request = self._request
        outer = request.slot_path
        request.slot_path = self._path
        try:
            return self._item(*args, **kwargs)
        finally:
            request.slot_path = outer


def query_slot(econtext, name):
    """Compute the result of a slot expression.

    Nothing is rendered if there is no such slot for this view and context.
    Any error that happens beyond that is raised.
    """
    request = econtext.get("request")  # mandatory.
    context = econtext.get("context", object())
    view = econtext.get("view", object())
    ui = econtext.get("ui")
    if ui is None:
        ui = request.get(UI)

    found = ui.slots.lookup(request, view, context, name=name)
    if next(found, None) is None:
        return None

    # Still a LookupError if several slots are as specific as each other.
    manager = ui.slots.fetch(request, view, context, name=name)
    if manager.__evaluate__(request, view=view, context=context):
        return None

    if manager.__metadata__.isclass:
        manager = manager()

    subslots = [
        SlotItem(subslot, request, (name, item_name))
        for item_name, subslot in ui.subslots.match_grouped(
            request, manager, view, context
        ).items()
        if not subslot.__evaluate__(
            request, manager=manager, view=view, context=context)
    ]
    # A slot can have a template, with other slots.
    outer = request.slot_path
    request.slot_path = (name,)
    try:
        return manager(request, view=view, context=context, items=subslots)
    finally:
        request.slot_path = outer


class SlotExpr:
    """
    This is the interpreter of a slot: expression
    """

    def __init__(self, expression):
        self.expression = expression

    def __call__(self, target, engine):
        slot_name = self.expression.strip()
        value = template(
            "query_slot(econtext, name)",
            query_slot=Symbol(query_slot),  # ast of query_slot
            name=ast.Constant(slot_name),  # our name parameter to query_slot
            mode="eval",
        )
        return [ast.Assign(targets=[target], value=value)]


# Not when an UI is installed: a template can be loaded before.
EXPRESSION_TYPES["slot"] = SlotExpr


@dataclass(kw_only=True, slots=True, repr=False)
class UI(Installable):
    __provides__ = ["UI"]

    slots: Registry = field(default_factory=SlotRegistry)
    subslots: Registry = field(default_factory=SubSlotRegistry)
    layouts: Registry = field(default_factory=LayoutRegistry)
    templates: Templates = field(default_factory=Templates)
    macros: Templates = field(default_factory=Templates)
    # In the order of the page: a style can override the previous ones.
    resources: NeededResources = field(default_factory=NeededResources)

    def __post_init__(self):
        if isinstance(self.resources, (set, frozenset)):
            raise TypeError(
                "The order of a set changes at each start: "
                "the resources must be given as a list.")
        if not isinstance(self.resources, NeededResources):
            self.resources = NeededResources(self.resources)

    def install(self, application):
        application.services.register_value(UI, self)
        # A slot can answer: see `show_view`.
        application.wrap_resolver(slot_views)

    def resource_url(self, request, path: str) -> str:
        """The URL of a file of a library, like an image, for a template."""
        manager = request.get(BoundResources).manager
        return manager.url_for(path, request.application_uri)

    def __or__(self, other: "UI"):
        if not isinstance(other, UI):
            return NotImplemented
        return self.__class__(
            slots=self.slots | other.slots,
            subslots=self.subslots | other.subslots,
            layouts=self.layouts | other.layouts,
            templates=self.templates | other.templates,
            macros=self.macros | other.macros,
            resources=self.resources | other.resources,
        )

    def __ior__(self, other: "UI"):
        if not isinstance(other, UI):
            return NotImplemented
        # New ones: the current ones may be shared with other interfaces.
        self.slots = self.slots | other.slots
        self.subslots = self.subslots | other.subslots
        self.layouts = self.layouts | other.layouts
        self.templates = self.templates | other.templates
        self.macros = self.macros | other.macros
        self.resources = self.resources | other.resources
        return self
