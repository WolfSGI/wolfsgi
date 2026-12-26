import pathlib
import structlog
from wolfsgi.wsgi import Application
from wolfsgi.core.resolvers.routing import RouteResolver
from wolfsgi.wsgi.resources import ResourceManager
from html_resources.store import Repository
from .views import router, library
from ticketed_filestore.fs import BushyStorage
from ticketed_filestore.infos import JSONInfos
from .storage import StorageService


logger = structlog.get_logger("example.upload")

# HELPER
HERE = pathlib.Path(__file__).parent.resolve()
UPLOADS = HERE / "uploads"

# Application
app = Application(
    resolver=RouteResolver(router=router),
)

libraries = Repository()
libraries.add(library)


# Install all the services
app.use(
    ResourceManager(libraries, '/static'),
    StorageService(
        BushyStorage('example', UPLOADS / "data", infos=JSONInfos(
            BushyStorage('example', UPLOADS / "infos")))
    ),
)
