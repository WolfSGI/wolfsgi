import structlog
from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager
from orjson import dumps, loads
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.orm import registry
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.main import default_registry
from wolfsgi.core.container import Phase, closing
from wolfsgi.core.pluggability import Installable


logger = structlog.get_logger("wolfsgi.sql.asyncio")


class AsyncSQLDatabase(Installable):
    """The `SQLDatabase`, for the async views of an ASGI application.

    The url needs an async driver: "sqlite+aiosqlite:///app.db",
    "postgresql+asyncpg://..." The other options are those of the engine, such
    as `pool_size`.
    """

    engine: AsyncEngine

    def __init__(
            self,
            url: str, *,
            echo: bool = False,
            registries: Collection[registry] = (default_registry,),
            **options
    ):
        self.engine = create_async_engine(
            url,
            echo=echo,
            json_serializer=dumps,
            json_deserializer=loads,
            **options
        )
        self.registries = frozenset(registries)

    def install(self, app):
        app.services.register_factory(
            AsyncSession,
            self.sqlsession,
            # At the end of the lifespan: its connections belong to the loop.
            on_registry_close=self.engine.dispose)
        app.events.lifecycle.on_init.connect(self.initialize)

    async def initialize(self, _=None):
        """Create the missing tables."""
        async with self.engine.begin() as connection:
            for tables in self.registries:
                await connection.run_sync(tables.metadata.create_all)
        logger.info(f'Database {self} has been initialized.')

    @closing(Phase.COMMIT)
    @asynccontextmanager
    async def sqlsession(self) -> AsyncIterator[AsyncSession]:
        """The SQL session of a request, committed if nothing has failed.

        What was read can still be used after the SQL commit, by a stream or a
        WebSocket for instance. A relation has to be loaded by the query, with
        `selectinload`: reading an attribute can't wait for the database.
        """
        async with AsyncSession(
                self.engine,
                expire_on_commit=False,
                close_resets_only=False
        ) as session:
            yield session
            try:
                await session.commit()
            except Exception:
                # As in `SQLDatabase`: the next request would commit it.
                await session.rollback()
                raise
