import pytest
import wrapt
from kettu.headers import ContentType
from wolfsgi.core import formats
from wolfsgi.core.decorators import ondemand, responds
from wolfsgi.core.pipeline import chain_wrap
from wolfsgi.core.request import BaseRequest
from wolfsgi.core.resolvers import APIView
from wolfsgi.core.resolvers.routing import get_endpoints
from wolfsgi.core.response import BaseResponse


class Request(BaseRequest):
    """What the formats need of a request."""
    response_cls = BaseResponse
    method = scheme = querystring = remote_addr = path = root_path = None
    host = body = body_length = data = headers = None

    def bind(self, registry): ...


@pytest.fixture
def request_():
    return Request({})


def answer(request, returned, *args, **kwargs):
    found = responds(*args, **kwargs)(lambda request: returned)(request)
    return found.status, found.headers.get("Content-Type"), found.body


ROWS = [{"name": "Ana, B", "age": 3, "secret": "x"}, {"name": "Zoé", "age": 4}]


@pytest.mark.parametrize("returned, arguments, options, expected", (
    ({"a": 1}, [formats.JSON], {}, (200, "application/json", b'{"a":1}')),
    ([1], [formats.JSON], {"status": 201}, (201, "application/json", b"[1]")),
    ([(1, "é"), (2, 'a"b')], [formats.CSV], {},
     (200, "text/csv;charset=utf-8", '1,é\r\n2,"a""b"\r\n')),
    (ROWS, [formats.CSV], {"columns": ("name", "age"), "delimiter": ";"},
     (200, "text/csv;charset=utf-8", "name;age\r\nAna, B;3\r\nZoé;4\r\n")),
    (b"%PDF", [formats.Raw], {"content_type": "application/pdf"},
     (200, "application/pdf", b"%PDF")),
))
def test_formats(request_, returned, arguments, options, expected):
    assert answer(request_, returned, *arguments, **options) == expected


def test_a_response_is_left_untouched(request_):
    finished = BaseResponse(204)
    assert responds(formats.JSON, status=201)(
        lambda request: finished)(request_) is finished


def test_without_a_format(request_):
    assert answer(request_, None, None, status=204) == (204, None, None)
    assert answer(request_, BaseResponse(202, "a"), None, status=204) == (
        202, None, "a")
    # Even an empty one: something is wrong in the view.
    for data in ({}, "", {"name": "Ana"}):
        with pytest.raises(TypeError, match="Unable to render type"):
            answer(request_, data, None, status=204)
    with pytest.raises(TypeError, match="no option columns"):
        responds(None, status=204, columns=("name",))

    view = responds(None, status=204, responses={404: "Unknown."})(id)
    found = responds.find(view)
    assert (found.format, found.status) == (None, 204)
    assert found.responses == {404: "Unknown."}


def test_a_tuple_is_some_data(request_):
    assert answer(request_, ([1], [2]), formats.CSV)[::2] == (
        200, "1\r\n2\r\n")
    with pytest.raises(TypeError):
        answer(request_, ([1], 202), formats.JSON)


@pytest.mark.parametrize("options", (
    {"colums": ("name",)}, {"statuts": 201}, {"content_type": "text/plain"}))
def test_an_unknown_option_is_refused(options):
    with pytest.raises(TypeError):
        responds(formats.CSV, **options)


def test_an_application_adds_a_format(request_):
    class Shout(formats.Format):
        content_type = ContentType("text/plain", {})

        def __init__(self, *, mark="!"):
            self.mark = mark

        def serialize(self, data):
            return data.upper() + self.mark

    assert answer(request_, "hey", Shout, mark="?") == (
        200, "text/plain", "HEY?")


def test_a_format_that_reads_the_request(request_):
    class Greeting(formats.Raw):

        def render(self, request, data):
            return f"{super().render(request, data)} {request.params['name']}"

    request_.params["name"] = "Ana"
    assert answer(request_, "Hello", Greeting, content_type="text/plain") == (
        200, "text/plain", "Hello Ana")


def test_without_a_request():
    """For a file, a mail, or the message of a WebSocket."""
    assert formats.JSON().serialize([1]) == b"[1]"
    assert formats.CSV(columns=["name", "age"]).serialize(ROWS) == (
        'name,age\r\n"Ana, B",3\r\nZoé,4\r\n')
    assert formats.Raw(content_type="text/plain").serialize("a") == "a"


def test_raw():
    @wrapt.decorator
    def decorator(wrapped, instance, args, kwargs):
        return [wrapped(*args, **kwargs)]

    class View(APIView):
        @responds(formats.JSON)
        @decorator
        def GET(self, request):
            return self

    view = View()
    assert responds.raw(view.GET, None) == [view]


def test_responds_twice():
    as_json = responds(formats.JSON)(lambda request: {})
    with pytest.warns(UserWarning, match="already has a @responds") as told:
        responds(formats.CSV)(as_json)
    # This line, and not one of wolfsgi.
    assert told[0].filename == __file__


def test_find():
    def middleware(handler):
        return lambda *args: handler(*args)

    def view(request):
        return [[1]]

    # The same view in two formats.
    as_json, as_csv = responds(formats.JSON)(view), responds(formats.CSV)(view)
    assert type(responds.find(as_json).format) is formats.JSON
    assert type(responds.find(as_csv).format) is formats.CSV
    assert type(responds.find(
        chain_wrap([middleware], as_csv)).format) is formats.CSV
    assert responds.find(view) is None

    assert responds.find(as_json, outermost=True) is responds.find(as_json)
    covered = wrapt.decorator(lambda *args: None)(as_json)
    assert responds.find(covered) is responds.find(as_json)
    assert responds.find(covered, outermost=True) is None

    assert responds.find(covered, formats.JSON) is responds.find(as_json)
    assert responds.find(as_json, formats.JSON, outermost=True)
    assert responds.find(as_json, formats.CSV) is None
    assert responds.find(responds(None)(view), formats.JSON) is None

    class View(APIView):
        @responds(formats.JSON, responses={409: "Taken."})
        @ondemand
        def GET(self, request: BaseRequest): ...

        @ondemand
        @responds(formats.CSV)
        def POST(self, request): ...

        def PUT(self, request): ...

    found = {
        method: responds.find(chain_wrap([middleware], endpoint))
        for endpoint, (method,) in get_endpoints(View)}
    assert found["GET"].responses == {409: "Taken."}
    assert type(found["POST"].format) is formats.CSV
    assert found["PUT"] is None
