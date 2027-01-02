"""A form displayed in a page that is not its own, like a slot."""
import re
import colander
import pytest
from chameleon_rs.zpt.template import PageTemplate
from collections import Counter
from webtest import TestApp
from wolfsgi.composed import ComposedPage
from wolfsgi.form import Form, trigger
from wolfsgi.form.wizard import Step, Wizard
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.rendering import renderer, responds
from wolfsgi.wsgi.rendering.embedded import embed, show_view
from wolfsgi.wsgi.rendering.templates import EXPRESSION_TYPES
from wolfsgi.wsgi.rendering.ui import UI


LAYOUT = PageTemplate(
    "<html><body>${structure: content}"
    "<aside>${structure: slot:aside}</aside></body></html>",
    expression_types={**PageTemplate.expression_types, **EXPRESSION_TYPES})


def create_schema(field):
    schema = colander.Schema()
    schema.add(colander.SchemaNode(colander.String(), name=field))
    return schema


def create_form(field):

    class FieldForm(Form):

        def get_schema(self, request, *, context=None):
            return create_schema(field)

        @trigger(name="save", title="Save")
        def save(self, request, data, *, context=None):
            values = self.get_form(request, context=context).validate(data)
            return Response.redirect(f"/saved/{values[field]}")

    return FieldForm()


class Tabs(ComposedPage):

    def render(self, request, sections, *, context=None):
        return "".join(section.content or "" for section in sections)


def create_tabs(*names, **options):
    tabs = Tabs(show_all=True, **options)
    for name in names:
        tabs.register(..., name=name)(create_form(name))
    return tabs


def create_client(page, aside, url):
    """A page, and a view that has its own route and is in a slot too."""
    app = Application()
    ui = UI()
    app.use(ui)

    @ui.layouts.register(..., name="")
    @renderer(template=LAYOUT, layout_name=None)
    def layout(request, *, view, context, name, content):
        return {"content": content}

    @ui.slots.register(..., name="aside")
    def show_aside(request, *, view, context, items):
        if view is aside:
            return ""
        with embed(request, url, "aside"):
            return responds.raw(aside.GET, request, layout_name=None)

    app.resolver.router.register("/")(page)
    app.resolver.router.register(url)(aside)
    return TestApp(app)


def get_actions(page):
    ids = Counter(re.findall(r'\bid="([^"]+)"', page.text))
    assert ids and set(ids.values()) == {1}
    return [form.get("action", "") for form in page.html("form")]


@pytest.mark.parametrize("page, actions", (
    (create_form("city"), [""]),
    (create_tabs("a", "b"), ["?page=a", "?page=b"]),
))
def test_form_in_a_slot(page, actions):
    client = create_client(page, create_form("mail"), "/newsletter")
    page = client.get("/")
    assert get_actions(page) == [*actions, "/newsletter"]

    form = page.forms["form-aside"]
    form["mail"] = "me"
    assert form.submit("save", status=303).location.endswith("/saved/me")

    # The errors are on the page of the form, that has it only once.
    form["mail"] = ""
    answer = form.submit("save")
    assert answer.request.path == "/newsletter"
    assert "Required" in answer and get_actions(answer) == [""]


def test_composed_page_in_a_slot():
    client = create_client(
        create_form("city"), create_tabs("x", "y"), "/tabs")
    page = client.get("/")
    assert get_actions(page) == ["", "/tabs?page=x", "/tabs?page=y"]
    assert 'id="deformField1-aside__x"' in page


def test_wizard_in_a_slot():

    class TwoSteps(Wizard):
        steps = tuple(
            Step(name, create_schema(name)) for name in ("one", "two"))

        def get_data(self, request, *, context=None):
            return {}

        def render(self, request, sections, *, context=None):
            return "".join(section.content or "" for section in sections)

        def conclude(self, request, values, *, context=None):
            return Response.redirect("/")

    client = create_client(create_form("city"), TwoSteps(), "/steps")
    assert get_actions(client.get("/")) == ["", "/steps?step=one"]


def test_ids_of_any_name():
    name = "compte été"
    client = create_client(
        create_tabs(name), create_form("mail"), "/newsletter")
    page = client.get("/")
    assert get_actions(page) == [
        "?page=compte%20%C3%A9t%C3%A9", "/newsletter"]
    assert 'id="deformField1-compte_20_e9t_e9"' in page


# Those that only live in their slot.

def create_slot_client(page, view):
    app = Application()
    ui = UI()
    app.use(ui)

    @ui.layouts.register(..., name="")
    @renderer(template=LAYOUT, layout_name=None)
    def layout(request, *, view, context, name, content):
        return {"content": content}

    form = view

    @ui.slots.register(..., name="aside")
    def show_aside(request, *, view, context, items):
        return show_view(request, form)

    app.resolver.router.register("/page")(page)
    return TestApp(app)


@pytest.mark.parametrize("url, page, actions, after_error", (
    ("/page", create_form("city"), [""], ["/page"]),
    ("/page?q=1", create_form("city"), [""], ["/page?q=1"]),
    # A tab can have the name of the slot.
    ("/page", create_tabs("aside", "b"), ["?page=aside", "?page=b"],
     ["/page?page=aside", "/page?page=b"]),
    ("/page?page=b", create_tabs("aside", "b"), ["?page=aside", "?page=b"],
     ["/page?page=aside", "/page?page=b"]),
))
def test_form_that_lives_in_a_slot(url, page, actions, after_error):
    client = create_slot_client(page, create_form("mail"))
    slot = url.replace("/page", "/page/@@slot:aside", 1)
    page = client.get(url)
    assert get_actions(page) == [*actions, slot]

    form = page.forms["form-slot-aside"]
    form["mail"] = ""
    answer = form.submit("save", status=200)
    assert answer.text.count("Required") == 1
    # The forms of the page are not sent to the slot.
    assert get_actions(answer) == [*after_error, slot]
    assert get_actions(client.get(slot)) == [*after_error, slot]

    form = answer.forms["form-slot-aside"]
    form["mail"] = "me"
    assert form.submit("save", status=303).location.endswith("/saved/me")

    # Nor those of the slot to the page.
    form = next(iter(answer.forms.values()))
    form[form.html.find("input", type="text")["name"]] = "there"
    assert form.submit("save", status=303).location.endswith("/saved/there")


def test_composed_page_that_lives_in_a_slot():
    client = create_slot_client(
        create_form("city"), create_tabs("x", "y"))
    page = client.get("/page?q=1")
    assert get_actions(page) == [
        "", "/page/@@slot:aside?q=1&page=x", "/page/@@slot:aside?q=1&page=y"]

    form = page.forms["form-slot-aside__y"]
    form["y"] = ""
    answer = form.submit("save")
    assert "Required" in answer
    # A single `page`, even if the URL already had one.
    assert get_actions(answer) == [
        "/page?q=1&page=y", "/page/@@slot:aside?q=1&page=y"]
    form = answer.forms["form-slot-aside__y"]
    form["y"] = "me"
    assert form.submit("save", status=303).location.endswith("/saved/me")


def test_wizard_that_lives_in_a_slot():
    """It goes from a step to another in the same page."""
    data, concluded = {}, []

    class TwoSteps(Wizard):
        steps = tuple(
            Step(name, create_schema(name)) for name in ("one", "two"))

        def get_data(self, request, *, context=None):
            return data

        def save_step(self, request, step, values, *, context=None):
            data[step.name] = values

        def forget(self, request, *, context=None):
            data.clear()

        def render(self, request, sections, *, context=None):
            return "".join(section.content or "" for section in sections)

        def conclude(self, request, values, *, context=None):
            concluded.append(values)
            return Response.redirect("/page")

        def PUT(self, request, *, context=None):
            return Response.json(self.get_step(request).name)

    client = create_slot_client(create_form("city"), TwoSteps())
    page = client.get("/page")
    for name in ("one", "two"):
        form = page.forms["form-slot-aside"]
        assert form.action == f"/page/@@slot:aside?step={name}"
        # A widget that uploads its files.
        assert client.put(form.action).json == name
        form[name] = name
        page = form.submit("next" if name == "one" else "save").follow()
    assert concluded == [{"one": {"one": "one"}, "two": {"two": "two"}}]
    assert page.request.path == "/page"
