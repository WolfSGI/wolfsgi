from autorouting.matchers import Matcher
from kettu.headers import Query
from authsources.identity import User
from wolfsgi.core.resolvers.routing import Router
from wolfsgi.core.decorators import ondemand
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.core.services.post import Mailman
from wolfsgi.wsgi import Application, Request, Response


class ContentTypeMatcher(Matcher):

    def __init__(self, *values: str):
        self.values: tuple[str] = tuple(values)

    def matches(self, request: Request):
        return request.headers.accept.negotiate(self.values)


routes = Router()


@routes.register('/')
@responds(formats.HTML)
@renderer(template='views/index')
def index(request):
    return {
        'user': request.get(User),
    }


@routes.register('/test/ondemand')
@responds(formats.HTML)
@renderer
@ondemand
def ondemand(root: Application):
    return f"I got the root : {root.__class__.__name__}"


@routes.register('/test/bare')
@responds(formats.HTML)
@renderer(layout_name=None)
def bare(request):
    return "This is my bare view"


@routes.register('/test/json')
@responds(formats.JSON)
def json_view(request):
    return {"key": "value"}


@routes.register(
    '/test/negotiate',
    requirements={"request": ContentTypeMatcher('application/json')})
@responds(formats.JSON)
def test_json_negotiation(request):
    return {"key": "value"}


@routes.register(
    '/test/negotiate',
    priority=1,
    requirements={"request": ContentTypeMatcher('text/html')})
@responds(formats.HTML)
def test_html_negotiation(request):
    return "key : value"


def some_pipe(handler):
    def some_filter(request):
        query = request.get(Query)
        if query.get('die'):
            return Response.html('ouch, I died')
        return handler(request)
    return some_filter


@routes.register('/test/filtered', pipeline=(some_pipe,))
@responds(formats.HTML)
@renderer
def filtered(request):
    return "This is my filtered view"


@routes.register('/test/error')
def test2(request):
    raise NotImplementedError("Damn")


@routes.register('/test/mailer')
@responds(formats.HTML)
def mail(request):
    mailman = request.get(Mailman)
    mailman.post(
         'test@test.com', ['toto@test.com'], 'Test', 'A text.'
    )
    return 'I sent an email.'
