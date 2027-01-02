import pathlib
import structlog
import http_session_file
from postrider import create_message
from html_resources.resources import JSResource, CSSResource
from html_resources.store import Filestore, Repository
from wolfsgi.wsgi import Application
from wolfsgi.wsgi.middlewares import HTTPSession
from wolfsgi.core.resolvers.traject import TrajectResolver
from wolfsgi.wsgi.services.auth import SessionAuthenticator
from wolfsgi.wsgi.services.flash import Flash
from wolfsgi.core.services.post import PostOffice
from wolfsgi.wsgi.resources import ResourceManager
from wolfsgi.wsgi.rendering.templates import Templates
from wolfsgi.wsgi.rendering.ui import UI
from wolfsgi.jwt import JWTService
from wolfsgi.sql import SQLDatabase

from . import (  # noqa
    actions, factories, login, models, resources, store, ui, users, views)


logger = structlog.get_logger("example.traject")
HERE = pathlib.Path(__file__).parent.resolve()


libraries = Repository()
libraries.add(
    Filestore.from_package_directory(
        'deform:static',
        'deform:static'
    )
)
libraries.add(resources.static)
libraries.add(resources.my_super_lib)
libraries.add(resources.my_lib)


app = Application(
    resolver=TrajectResolver(
        contexts=factories.registry,
        views=views.registry | login.registry
    ),
    middlewares=[
        HTTPSession(
            store=http_session_file.FileStore(
                HERE / 'sessions', 3000
            ),
            secret="secret",
            salt="salt",
            cookie_name="cookie_name",
            secure=False,
            TTL=3000
        )
    ]
)

app.services.register_value(store.Stores, store.stores)
app.services.register_value(actions.Actions, actions.actions)


app.use(
    ResourceManager(libraries, '/static'),
    JWTService(
        private_key=HERE / 'identities' / 'jwt.priv',
        public_key=HERE / 'identities' / 'jwt.pub'
    ),
    PostOffice(
        path=HERE / 'test.mail',
        create_message=create_message
    ),
    SQLDatabase(
        url=f"sqlite:///{HERE / 'database.db'}",
        registries=[models.sql_registry],
    ),
    SessionAuthenticator(
        sources={"users": users.source},
        user_key="user"
    ),
    Flash(),
    UI(
        slots=ui.slots,
        subslots=ui.subslots,
        layouts=ui.layouts,
        templates=Templates('templates'),
        resources=[
            CSSResource(
                "/bootstrap@5.0.2/dist/css/bootstrap.min.css",
                root="https://cdn.jsdelivr.net/npm",
                integrity="sha384-EVSTQN3/azprG1Anm3QDgpJLIm9Nao0Yz1ztcQTwFspd3yD65VohhpuuCOmLASjC",  # noqa
                crossorigin="anonymous"
            ),
            CSSResource(
                "/bootstrap-icons@1.11.1/font/bootstrap-icons.css",
                root="https://cdn.jsdelivr.net/npm",
                integrity="sha384-4LISF5TTJX/fLmGSxO53rV4miRxdg84mZsxmO8Rx5jGtp/LbrixFETvWa5a6sESd",  # noqa
                crossorigin="anonymous"
            ),
            JSResource(
                "/bootstrap@5.0.2/dist/js/bootstrap.bundle.min.js",
                root="https://cdn.jsdelivr.net/npm",
                bottom=True,
                integrity="sha384-MrcW6ZMFYlzcLA8Nl+NtUVF0sA7MsXsP1UyJoMp4YLEuNSfAP+JcXn/tWtIaxVXM",  # noqa
                crossorigin="anonymous"
            ),
            JSResource(
                "/jquery-3.7.1.min.js",
                root="https://code.jquery.com",
                integrity="sha256-/JqT3SQfawRcv/BIHPThkBvs0OEvtFFmqPF/lYI/Cxo=",  # noqa
                crossorigin="anonymous"
            )
        ]
    )
)


#### Example of lifecycle events
@app.events.lifecycle.on_request.connect
def echo_request(app, *, request):
    logger.info(f"Request created: {request}")


@app.events.lifecycle.on_response.connect
def echo_response(app, *, response):
    logger.info(f"Response returned: {response}")
