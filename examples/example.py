from granian import Granian
from minicli import cli, run
from pathlib import Path
from socket import gethostbyname
import threading


# As many requests at the same time. By default, granian allows hundreds of
# them, but there are only 15 SQL connections: the others would wait for one.
THREADS = 4


def serve(create, host: str, port: int, interface: str = "wsgi"):
    """Serve the application that the function creates.

    granian calls it in another process, the one that answers the requests. A
    single one: two processes can't open the same ZODB file.
    """
    # On an ASGI server, wolf has its own threads.
    threads = {"blocking_threads": THREADS} if interface == "wsgi" else {}
    Granian(
        f"{Path(__file__).resolve()}:{create.__name__}", factory=True,
        interface=interface, address=gethostbyname(host), port=port, **threads
    ).serve()


def start(app):
    app.events.lifecycle.on_init.send(app)
    return app


def routing_app():
    from wsgi.routing.app import app
    return start(app)


def traject_app():
    from wsgi.traject.app import app
    return start(app)


def zodb_app():
    from wsgi.zodb.app import app
    return start(app)


def zodb_lazy_app():
    from wsgi.zodb_lazy.app import app
    return start(app)


def graphql_app():
    from wsgi.gql.app import app
    return start(app)


def upload_app():
    from wsgi.fileupload.app import app
    return start(app)


def jobs_app():
    from wsgi.jobs.app import app
    return start(app)


def websockets_app():
    from wsgi.ws.app import app, websocket_runner
    start(app)
    wst = threading.Thread(target=websocket_runner)
    wst.daemon = True
    wst.start()
    return app


def api_app():
    # An ASGI server starts the application itself.
    from asgi.api.app import app
    return app


def openapi_app():
    from asgi.openapi.app import create_app
    return create_app()


def profile_app():
    from wsgi.profile.app import create_app
    return start(create_app("password", "messaging", "cousers"))


def wizard_app():
    from wsgi.wizard.app import create_app
    return start(create_app(Path("sessions")))


def slot_views_app():
    from wsgi.slot_views.app import create_app
    return start(create_app(Path("sessions")))


# What exists on both servers: the one added last has the name of its server
# first.
def wsgi_openapi_app():
    from wsgi.openapi.app import create_app
    return start(create_app())


def asgi_traject_app():
    from asgi.traject.app import app
    return app


def asgi_graphql_app():
    from asgi.gql.app import app
    return app


def all_apps():
    from wolfsgi.wsgi import Mapping

    return Mapping({
        "/routing": routing_app(),
        "/upload": upload_app(),
        "/graphql": graphql_app(),
        "/traject": traject_app(),
        "zodb": zodb_app(),
        "/jobs": jobs_app(),
    })


@cli
def routing(host: str="0.0.0.0", port: int=8000):
    serve(routing_app, host, port)


@cli
def traject(host: str="0.0.0.0", port: int=8000):
    serve(traject_app, host, port)


@cli
def zodb(host: str="0.0.0.0", port: int=8000):
    serve(zodb_app, host, port)


@cli
def zodb_lazy(host: str="0.0.0.0", port: int=8000):
    serve(zodb_lazy_app, host, port)


@cli
def graphql(host: str="0.0.0.0", port: int=8000):
    serve(graphql_app, host, port)


@cli
def upload(host: str="0.0.0.0", port: int=8000):
    serve(upload_app, host, port)


@cli
def jobs(host: str="0.0.0.0", port: int=8000):
    serve(jobs_app, host, port)


@cli
def websockets(host: str="0.0.0.0", port: int=8000):
    serve(websockets_app, host, port)


@cli
def profile(host: str="0.0.0.0", port: int=8000):
    serve(profile_app, host, port)


@cli
def wizard(host: str="0.0.0.0", port: int=8000):
    serve(wizard_app, host, port)


@cli
def slot_views(host: str="0.0.0.0", port: int=8000):
    serve(slot_views_app, host, port)


@cli
def api(host: str="0.0.0.0", port: int=8000):
    serve(api_app, host, port, interface="asgi")


@cli
def openapi(host: str="0.0.0.0", port: int=8000):
    serve(openapi_app, host, port, interface="asgi")


@cli
def wsgi_openapi(host: str="0.0.0.0", port: int=8000):
    serve(wsgi_openapi_app, host, port)


@cli
def asgi_traject(host: str="0.0.0.0", port: int=8000):
    serve(asgi_traject_app, host, port, interface="asgi")


@cli
def asgi_graphql(host: str="0.0.0.0", port: int=8000):
    serve(asgi_graphql_app, host, port, interface="asgi")


@cli
def all(host: str="0.0.0.0", port: int=8000):
    serve(all_apps, host, port)


if __name__ == '__main__':
    run()
