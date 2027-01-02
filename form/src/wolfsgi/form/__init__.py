"""Wolf Form
"""

from abc import ABC, abstractmethod
from itertools import count
from typing import Mapping

import deform
import colander
from fct_annotate import annotation
from kettu.datastructures import Data
from kettu.exceptions import HTTPError
from prejudice.utils import resolve_constraints
from wolfsgi.wsgi.rendering.embedded import Embedded
from wolfsgi.wsgi.rendering.html import BoundResources
from wolfsgi.core.resolvers import APIView
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.core.abc.request import RequestProtocol
from wolfsgi.core.abc.response import ResponseProtocol
from wolfsgi.form.csrf import MESSAGE, CSRFNode, CSRFToken, TOTPCSRF
from wolfsgi.form.slots import send_back, show_form, take_back


__all__ = ["Form", "show_form", "trigger", "TOTPCSRF"]


@annotation('form_button')
class trigger:
    """Form Trigger, defining form actions to use as deform buttons.
    """
    name: str
    title: str
    order: int = 0
    # The classes of the button.
    css: str = ""
    # As those of a slot. If one refuses, there is no button and no action.
    conditions: tuple = ()

    @classmethod
    def find(cls, component):
        """Find decorated methods ordered by `order`.
        """
        return sorted(
            tuple(super().find(component)),
            key=lambda x: (x[0]["order"], x[0]["name"])
        )


class Form(ABC, APIView):
    """Form View using the trigger decorator to define form actions.
    """
    button_name = "__trigger__"
    # Only if `TOTPCSRF` is installed: see `wolfsgi.form.csrf`.
    csrf = True

    def __init__(self):
        self.triggers = {}
        self.conditions = {}
        self.buttons = []

        for ann, func in trigger.find(self):
            self.triggers[ann["name"]] = func
            self.conditions[ann["name"]] = ann["conditions"]
            self.buttons.append(
                deform.form.Button(
                    value=self.button_name,
                    name=ann["name"],
                    title=ann["title"],
                    css_class=ann["css"] or None
                )
            )

    def is_available(self, name: str, request, context) -> bool:
        return not resolve_constraints(
            self.conditions[name], request, view=self, context=context)

    def find_action(self, data):
        """The name of the submitted button, or None.
        """
        for name, value in data:
            if value == self.button_name and name in self.triggers:
                return name
        return None

    def is_protected(self, request: RequestProtocol) -> bool:
        return self.csrf and CSRFToken in request.services.registry

    def get_initial_data(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> Mapping:
        """Returns a mapping containing the initial form data.
        """
        return {}

    def get_appstruct(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> Mapping:
        """The values displayed at first, as they are: they can be incomplete.
        """
        return {}

    @abstractmethod
    def get_schema(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> colander.Schema:
        """Colander schema on which the form is based.

        The returned schema doesn't need to be bound. The binding of the
        schema is done in the `get_form` method.
        """

    def get_form(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> deform.form.Form:
        """Deform Form object used to render the actual form view.

        This method binds the Colander schema returned by `get_schema`
        using `request` and `context`.

        The form is populated by a deserialization of the mapping
        of the initial data fetched through `get_initial_data`.

        The necessary deform resources are then fed to the
        `NeededResources` service thanks to `include_resources`.

        The CSRF token is added to the bound schema, if `TOTPCSRF` is
        installed.

        In a larger page, the form is sent to the URL of its `Embedded`.
        """
        schema = self.get_schema(request, context=context).bind(
            request=request, context=context
        )
        initial_data = self.get_initial_data(request, context=context)
        if initial_data:
            appstruct = schema.deserialize(initial_data)
        if self.is_protected(request):
            # After the initial data, which have no token.
            schema.add(CSRFNode(name="csrf_token").bind(
                request=request, context=context))
        options = {}
        if embedded := request.get(Embedded, default=None):
            # The page can have several forms: each has its ids.
            options = {
                "action": embedded.url,
                "formid": f"form-{embedded.id}",
                "counter": (f"{n}-{embedded.id}" for n in count()),
            }
        form = deform.form.Form(schema, buttons=[
            button for button in self.buttons
            if self.is_available(button.name, request, context)
        ], **options)
        if initial_data:
            form.set_appstruct(appstruct)
        if values := self.get_appstruct(request, context=context):
            form.set_appstruct(values)
        self.include_resources(request, form)
        return form

    def include_resources(
            self,
            request: RequestProtocol,
            form: deform.form.Form) -> None:
        """Include the resources needed by the form widgets.
        """
        needed = request.get(BoundResources, default=None)
        if needed is not None:
            for rtype, resources in form.get_widget_resources().items():
                for resource in resources:
                    needed.add_resource(resource, rtype)

    @responds(formats.HTML)
    @renderer
    def GET(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> str:
        """Initial rendering of the form, or its errors if it is in a slot.
        """
        # Even with its errors: the page needs its resources.
        form = self.get_form(request, context=context)
        if (content := take_back(request)) is not None:
            return content
        return self.render_form(request, form, context=context)

    def render_form(
            self,
            request: RequestProtocol,
            form: deform.form.Form,
            *, context=None
    ) -> str:
        """Display the form, at first or with its errors.

        A `@renderer` with a template can put it in a page::

            @renderer(template="search", layout_name=None)
            def render_form(self, request, form, *, context=None):
                return {"form": form.render(), "results": [...]}
        """
        return form.render()

    def render_expired(
            self,
            request: RequestProtocol,
            data,
            *, context=None
    ) -> str:
        """Display the form again, with what was typed and a fresh token.
        """
        form = self.get_form(request, context=context)
        try:
            form.validate(data)
        except deform.exception.ValidationFailure:
            pass  # The fields show their own errors.
        form.error = colander.Invalid(form.schema, MESSAGE)
        return self.render_form(request, form, context=context)

    @responds(formats.HTML)
    @renderer
    def POST(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> str | ResponseProtocol:
        """Handling of the form submission through the POST method.

        The CSRF token is checked before the action, whatever it does.
        """
        return send_back(
            request, lambda: self.process(request, context=context))

    def process(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> str | ResponseProtocol:
        """Call the action, or display the form again."""
        data = request.get(Data).form or []
        name = self.find_action(data)
        if name is None or not self.is_available(name, request, context):
            raise HTTPError(400)
        if self.is_protected(request):
            token = next(
                (value for name, value in data if name == "csrf_token"), "")
            if not request.get(CSRFToken).verify(token):
                return self.render_expired(request, data, context=context)
        try:
            return self.triggers[name](request, data, context=context)
        except deform.exception.ValidationFailure as e:
            return self.render_form(request, e.field, context=context)
