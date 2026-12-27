"""The GraphQL of `wsgi/gql`, with async resolvers, on an ASGI server."""
import tempfile
from pathlib import Path
from wolfsgi.asgi import Application, RouteResolver
from wolfsgi.sql.asyncio import AsyncSQLDatabase
from .models import sql_registry
from .views import router


folder = Path(tempfile.mkdtemp(prefix="wolf_asgi_graphql_"))

app = Application(resolver=RouteResolver(router=router))
app.use(
    AsyncSQLDatabase(
        f"sqlite+aiosqlite:///{folder / 'example.db'}",
        registries=[sql_registry]),
)
