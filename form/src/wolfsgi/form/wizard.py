"""A form filled in several steps, saved one by one::

    class Subscription(Wizard):
        steps = (
            Step("person", PersonSchema(), title="Who are you?"),
            Step("address", AddressSchema(), title="Where do you live?"),
        )

        @renderer(template="wizard")
        def render(self, request, sections, *, context=None):
            return {"sections": sections}

        def validate(self, request, values, *, context=None):
            if values["person"]["country"] != values["address"]["country"]:
                raise InvalidStep("address", {"country": "Not yours."})

        def conclude(self, request, values, *, context=None):
            ...
            return Response.redirect("/")

The steps are in the URL: `?step=address`. Any of them can be opened, but the
wizard only ends once all of them are saved.
"""
from abc import abstractmethod
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
import colander
import deform
from http_session import Session
from kettu.exceptions import HTTPError
from wolfsgi.core.abc.response import ResponseProtocol
from wolfsgi.form import Form, trigger
from wolfsgi.wsgi import Response
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi.rendering.embedded import Embedded, Section, add_to_url
from wolfsgi.wsgi.rendering.renderer import Renderer
from wolfsgi.wsgi.rendering.slot_views import page_url


__all__ = ["InvalidStep", "Step", "Wizard"]


@dataclass(frozen=True, eq=False)
class Step:
    """A step of a wizard. The opened one is a service of the request."""
    name: str
    schema: colander.Schema
    title: str = ""
    description: str = ""
    icon: str = ""


class InvalidStep(Exception):
    """Raised by `Wizard.validate`: the step is displayed with these errors.

    `errors` has a message by field. The `message` is for the whole step.
    """

    def __init__(
            self, step: str, errors: Mapping[str, str] | None = None,
            message: str = ""):
        super().__init__(step, errors, message)
        self.step = step
        self.errors = errors or {}
        self.message = message


class Wizard(Form):
    """A form by step. The values are kept in the HTTP session until the end.

    To keep them elsewhere, such as in a document, replace `get_data`,
    `save_step` and `forget`.
    """

    steps: Sequence[Step] = ()
    # The variable of the URL that has the name of the step.
    selector = "step"

    def get_steps(self, request, *, context=None) -> Sequence[Step]:
        """The steps, that can depend on what is already saved.

        This is called several times by request: the schemas are to be built
        once, before.
        """
        return self.steps

    # The values of the steps.

    def get_key(self, request) -> str:
        return f"{type(self).__qualname__}:{request.path}"

    def get_data(self, request, *, context=None) -> Mapping[str, Any]:
        """The validated values of each saved step, by name."""
        return request.get(Session).get(self.get_key(request), {})

    def save_step(self, request, step: Step, values, *, context=None) -> None:
        data = self.get_data(request, context=context)
        request.get(Session)[self.get_key(request)] = {
            **data, step.name: values}

    def forget(self, request, *, context=None) -> None:
        """Called at the end, after `conclude`."""
        session, key = request.get(Session), self.get_key(request)
        if key in session:
            del session[key]

    # The end.

    def validate(self, request, values, *, context=None) -> None:
        """Check the values of all the steps together, by name of step.

        An `InvalidStep` leads back to its step.
        """

    @abstractmethod
    def conclude(
            self, request, values, *, context=None) -> ResponseProtocol:
        """What to do with the values of all the steps, once they are valid."""

    # The current step.

    def get_step(self, request, *, context=None) -> Step:
        if step := request.get(Step, default=None):
            return step
        steps = self.get_steps(request, context=context)
        name = request.query.get(self.selector)
        if name is None:
            return steps[0]
        for step in steps:
            if step.name == name:
                return step
        raise HTTPError(404)

    @contextmanager
    def open_step(self, request, step: Step) -> Iterator[None]:
        """What is called inside is for this step, whatever the URL says."""
        previous = request.get(Step, default=None)
        request.services.register_local_value(Step, step)
        try:
            yield
        finally:
            request.services.register_local_value(Step, previous)

    def get_url(self, request, step: Step) -> str:
        outer = request.get(Embedded, default=None)
        return add_to_url(
            outer.url if outer else page_url(request),
            self.selector, step.name)

    def get_schema(self, request, *, context=None) -> colander.Schema:
        return self.get_step(request, context=context).schema

    def get_form(self, request, *, context=None) -> deform.Form:
        form = super().get_form(request, context=context)
        step = self.get_step(request, context=context)
        steps = self.get_steps(request, context=context)
        form.action = self.get_url(request, step)
        hidden = {"next"} if step.name == steps[-1].name else {"save"}
        if step.name == steps[0].name:
            hidden.add("previous")
        form.buttons = [
            button for button in form.buttons if button.name not in hidden]
        return form

    def get_appstruct(self, request, *, context=None) -> Mapping:
        step = self.get_step(request, context=context)
        return self.get_data(request, context=context).get(step.name, {})

    # The browsers use the first button for the Enter key.

    @trigger(name="next", title="Next", order=1)
    def next(self, request, data, *, context=None):
        return self.advance(request, data, context, 1)

    @trigger(name="previous", title="Previous", order=2)
    def previous(self, request, data, *, context=None):
        try:
            return self.advance(request, data, context, -1)
        except deform.ValidationFailure:
            # An incomplete step doesn't prevent from going back.
            return self.move(request, context, -1)

    @trigger(name="save", title="Save", order=3)
    def save(self, request, data, *, context=None):
        return self.advance(request, data, context, 1)

    def advance(self, request, data, context, offset: int):
        values = self.get_form(request, context=context).validate(data)
        step = self.get_step(request, context=context)
        self.save_step(request, step, values, context=context)
        return self.move(request, context, offset)

    def move(self, request, context, offset: int):
        """Go to another step, or to the end after the last one."""
        current = self.get_step(request, context=context)
        steps = self.get_steps(request, context=context)
        names = [step.name for step in steps]
        position = max(names.index(current.name) + offset, 0)
        if position < len(steps):
            return Response.redirect(self.get_url(request, steps[position]))

        data = self.get_data(request, context=context)
        for step in steps:
            if step.name not in data:
                return Response.redirect(self.get_url(request, step))
        # Without those of the steps that no longer apply.
        values = {name: data[name] for name in names}
        self.validate(request, values, context=context)
        response = self.conclude(request, values, context=context)
        self.forget(request, context=context)
        return response

    # The display.

    @responds(formats.HTML)
    @renderer
    def GET(self, request, *, context=None) -> str | ResponseProtocol:
        with self.open_step(request, self.get_step(request, context=context)):
            content = responds.raw(
                super().GET, request, context=context, layout_name=None)
            return self.display(request, content, context)

    @responds(formats.HTML)
    @renderer
    def POST(self, request, *, context=None) -> str | ResponseProtocol:
        with self.open_step(request, self.get_step(request, context=context)):
            try:
                content = responds.raw(
                    super().POST, request, context=context, layout_name=None)
                return self.display(request, content, context)
            except InvalidStep as error:
                return self.display_errors(request, error, context)

    def PUT(self, request, *, context=None) -> ResponseProtocol:
        """The answer of the other form that this class inherits, as it is.

        This is for the widgets that upload their files.
        """
        form = super()
        if (func := getattr(form, request.method, None)) is None:
            allowed = [
                method for method in ("GET", "POST", "PUT", "PATCH", "DELETE")
                if hasattr(form, method)]
            raise HTTPError(405, headers={"Allow": ", ".join(allowed)})
        with self.open_step(request, self.get_step(request, context=context)):
            return func(request, context=context)

    PATCH = DELETE = PUT

    def display_errors(self, request, error: InvalidStep, context) -> str:
        step = next(
            step for step in self.get_steps(request, context=context)
            if step.name == error.step)
        with self.open_step(request, step):
            form = self.get_form(request, context=context)
            form.error = colander.Invalid(form.schema, error.message)
            for name, message in error.errors.items():
                field = form[name]
                field.error = colander.Invalid(field.schema, message)
            return self.display(
                request, self.render_form(request, form, context=context),
                context)

    def display(self, request, content, context) -> str | ResponseProtocol:
        if not isinstance(content, str):
            return content
        current = self.get_step(request, context=context)
        # The layout is that of the whole page.
        options = {"layout_name": None} if Renderer.find(self.render) else {}
        return self.render(request, [
            Section(
                step.name, step.title or step.name,
                self.get_url(request, step), step.name == current.name,
                content if step.name == current.name else None,
                step.icon, step.description)
            for step in self.get_steps(request, context=context)
        ], context=context, **options)

    @abstractmethod
    def render(
            self, request, sections: Sequence[Section], *, context=None
    ) -> str:
        """The content of the page: the menu, and the form of the opened step.

        It receives a `Section` for each step.
        """
