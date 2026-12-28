import datetime
import colander
import pytest
from html import escape
from http_session.meta import Store
from webtest import TestApp
from wolfsgi.form import TOTPCSRF, Form, trigger
from wolfsgi.form.wizard import InvalidStep, Step, Wizard
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.middlewares import HTTPSession
from wolfsgi.wsgi.composed import ComposedPage
from wolfsgi.wsgi.rendering.ui import UI


class MemoryStore(Store):
    TTL = 300

    def __init__(self):
        self.data = {}

    def get(self, sid):
        return dict(self.data.get(sid, {}))

    def set(self, sid, session):
        self.data[sid] = dict(session)

    def clear(self, sid):
        self.data.pop(sid, None)

    def delete(self, sid):
        self.data.pop(sid, None)

    def touch(self, sid):
        pass


def schema(**fields):
    node = colander.Schema()
    for name, typ in fields.items():
        node.add(colander.SchemaNode(typ(), name=name))
    return node


def menu(sections):
    return "".join(
        f'<a href="{escape(section.url)}">{escape(section.title)}</a>'
        for section in sections) + "".join(
            f"<h1>{section.title}</h1>{section.content}"
            for section in sections if section.content is not None)


class Accident(Wizard):
    steps = (
        Step("person", schema(name=colander.String, born=colander.Date),
             title="Person"),
        Step("company", schema(zip=colander.String), title="Company"),
        Step("guardian", schema(guardian=colander.String), title="Guardian"),
        Step("confirm", schema(place=colander.String), title="Confirm"),
    )

    def __init__(self):
        super().__init__()
        self.concluded = []

    def get_steps(self, request, *, context=None):
        person = self.get_data(request, context=context).get("person")
        minor = person and person["born"] > datetime.date(2010, 1, 1)
        return [
            step for step in self.steps if step.name != "guardian" or minor]

    def validate(self, request, values, *, context=None):
        if values["company"]["zip"] == values["confirm"]["place"]:
            raise InvalidStep(
                "company", {"zip": "Same as the place"}, "Please correct")

    def conclude(self, request, values, *, context=None):
        self.concluded.append(values)
        return Response.redirect("/done")

    def render(self, request, sections, *, context=None):
        return menu(sections)


def create_client(view, path="/"):
    app = Application(middlewares=[HTTPSession(
        store=MemoryStore(), secret="secret", secure=False)])
    app.use(TOTPCSRF(secret="secret"))
    ui = UI()
    app.use(ui)

    @ui.layouts.register(..., name="")
    def layout(request, *, view, context, name, content):
        return f"<html><body>{content}</body></html>"

    app.resolver.router.register(path)(view)
    return TestApp(app)


@pytest.fixture
def wizard():
    return Accident()


@pytest.fixture
def client(wizard):
    return create_client(wizard)


def names(page):
    return [button["name"] for button in page.html.find_all("button")
            if button.get("value") == "__trigger__"]


def fill(page, button="next", **values):
    for name, value in values.items():
        if name == "born":
            page.form.set("date", value)
        else:
            page.form[name] = value
    return page.form.submit(button)


def test_steps(client, wizard):
    page = client.get("/")
    assert names(page) == ["next"]
    assert page.text.count("<body>") == 1
    assert page.form.action == "?step=person"

    page = fill(page, name="Ana", born="1980-02-01")
    assert page.status_int == 303
    page = page.follow()
    assert page.request.url.endswith("/?step=company")
    assert names(page) == ["next", "previous"]
    assert "Guardian" not in page

    page = fill(page, zip="10115").follow()
    assert names(page) == ["previous", "save"]
    page = fill(page, "save", place="Berlin")
    assert page.location.endswith("/done")
    assert wizard.concluded == [{
        "person": {"name": "Ana", "born": datetime.date(1980, 2, 1)},
        "company": {"zip": "10115"}, "confirm": {"place": "Berlin"}}]

    # The next one is empty.
    assert client.get("/").form["name"].value == ""


def test_invalid_step(client):
    page = fill(client.get("/"), name="Ana")
    assert page.status_int == 200
    assert "Required" in page
    assert page.form["name"].value == "Ana"
    assert page.text.count("<body>") == 1
    # Nothing is saved.
    assert client.get("/").form["name"].value == ""


def test_previous(client):
    page = fill(client.get("/"), name="Ana", born="1980-02-01").follow()
    # What is valid is saved.
    page = fill(page, "previous", zip="10115").follow()
    assert page.form["name"].value == "Ana"
    assert page.form["date"].value == "1980-02-01"
    page = client.get("/?step=company")
    assert page.form["zip"].value == "10115"
    # What isn't doesn't prevent from going back.
    page = fill(page, "previous", zip="")
    assert page.location.endswith("?step=person")
    assert client.get("/?step=company").form["zip"].value == "10115"


def test_direct_access(client, wizard):
    client.get("/?step=unknown", status=404)
    client.get("/?step=guardian", status=404)
    page = fill(client.get("/?step=confirm"), "save", place="Berlin")
    # The first missing step.
    assert page.location.endswith("?step=person")
    page = fill(page.follow(), name="Ana", born="1980-02-01").follow()
    page = fill(page, zip="10115").follow()
    # What was typed is still there.
    assert page.form["place"].value == "Berlin"
    fill(page, "save")
    assert len(wizard.concluded) == 1


def test_steps_that_depend_on_the_values(client, wizard):
    page = fill(client.get("/"), name="Ana", born="2015-02-01").follow()
    page = fill(page, zip="10115").follow()
    assert page.request.url.endswith("?step=guardian")
    fill(page, guardian="Eva")
    page = fill(client.get("/"), born="1980-02-01").follow()
    fill(client.get("/?step=confirm"), "save", place="Berlin")
    assert set(wizard.concluded[0]) == {"person", "company", "confirm"}


def test_global_validation(client, wizard):
    page = fill(client.get("/"), name="Ana", born="1980-02-01").follow()
    page = fill(page, zip="10115").follow()
    page = fill(page, "save", place="10115")

    # The step that is wrong, with what was typed and the message.
    assert page.status_int == 200
    assert "<h1>Company</h1>" in page
    assert "Same as the place" in page
    assert "Please correct" in page
    assert page.form["zip"].value == "10115"
    assert page.form.action == "?step=company"
    assert names(page) == ["next", "previous"]
    assert page.text.count("<body>") == 1
    assert not wizard.concluded

    page = fill(page, zip="20095").follow()
    assert page.form["place"].value == "10115"
    assert fill(page, "save").location.endswith("/done")


def test_two_tabs(client, wizard):
    """They share the same values: the URL is the same."""
    one, two = client.get("/"), client.get("/")
    fill(one, name="Ana", born="1980-02-01")
    fill(two, name="Eva", born="1980-02-01")
    assert client.get("/").form["name"].value == "Eva"


def test_two_urls(wizard):
    client = create_client(wizard, "/{draft}")
    fill(client.get("/one"), name="Ana", born="1980-02-01")
    fill(client.get("/two"), name="Eva", born="1980-02-01")
    assert client.get("/one").form["name"].value == "Ana"


def test_expired(client):
    page = client.get("/")
    page.form["csrf_token"] = "wrong"
    page = fill(page, name="Ana", born="1980-02-01")
    assert "expired" in page
    assert page.form["name"].value == "Ana"


def test_other_storage():
    """The values are those of a document."""
    document = {"person": {"name": "Ana", "born": datetime.date(1980, 2, 1)}}

    class Edit(Accident):

        def get_data(self, request, *, context=None):
            return document

        def save_step(self, request, step, values, *, context=None):
            document[step.name] = values

        def forget(self, request, *, context=None):
            pass

        @trigger(name="draft", title="Draft", order=4)
        def draft(self, request, data, *, context=None):
            return Response.redirect("/draft")

    client = create_client(Edit())
    page = client.get("/")
    assert page.form["name"].value == "Ana"
    assert page.form.submit("draft").location.endswith("/draft")
    page = fill(client.get("/?step=company"), zip="10115")
    assert document["company"] == {"zip": "10115"}


def test_methods_of_the_widgets(client):
    """There is nothing to answer without a form that has them."""
    for method in ("PUT", "PATCH", "DELETE"):
        answer = client.request("/", method=method, status=405)
        assert answer.headers["Allow"] == "GET, POST"


class Uploading(Form):
    """The files of each step are kept apart."""

    def __init__(self):
        super().__init__()
        self.files = {}

    def PUT(self, request, *, context=None):
        step = request.get(Step)
        self.files.setdefault(step.name, []).append(request.query.get("field"))
        return Response.json({"id": step.name}, status=201)


class Report(Accident, Uploading):

    def conclude(self, request, values, *, context=None):
        found = {}
        for step in self.get_steps(request, context=context):
            with self.open_step(request, step):
                current = request.get(Step).name
                found[current] = self.files.get(current, [])
        assert request.get(Step).name == "confirm"
        return super().conclude(request, found, context=context)


@pytest.mark.parametrize("composed", (False, True))
def test_uploads(composed):
    report = Report()
    if composed:
        class Tabs(ComposedPage):
            def render(self, request, sections, *, context=None):
                return menu(sections)

        view = Tabs()
        view.register(..., name="report")(report)
        url = "/?page=report&step="
    else:
        view, url = report, "/?step="
    client = create_client(view)

    answer = client.put(f"{url}person&field=file", status=201)
    assert answer.json == {"id": "person"}
    client.put(f"{url}company&field=file", status=201)
    client.put(f"{url}unknown&field=file", status=404)
    answer = client.delete(f"{url}person&field=file", status=405)
    assert answer.headers["Allow"] == "GET, POST, PUT"

    page = fill(client.get(f"{url}person"), name="Ana", born="1980-02-01")
    page = fill(page.follow(), zip="10115").follow()
    fill(page, "save", place="Berlin")
    assert report.concluded == [
        {"person": ["file"], "company": ["file"], "confirm": []}]


def test_in_a_composed_page(wizard):

    class Tabs(ComposedPage):
        def render(self, request, sections, *, context=None):
            return menu(sections)

    tabs = Tabs()
    tabs.register(..., name="accident")(wizard)
    client = create_client(tabs)
    page = client.get("/?page=accident")
    assert page.form.action == "?page=accident&step=person"
    page = fill(page, name="Ana", born="1980-02-01").follow()
    page = fill(page, zip="10115").follow()
    assert page.request.url.endswith("?page=accident&step=confirm")
    page = fill(page, "save", place="10115")
    assert page.form.action == "?page=accident&step=company"
    assert page.text.count("<body>") == 1
