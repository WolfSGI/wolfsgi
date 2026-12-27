# wolfsgi.sql

A SQL session for each request of [wolf](https://github.com/WolfSGI/wolfsgi), with
SQLModel.

```python
from sqlmodel import select
from wolfsgi.core.decorators import ondemand
from wolfsgi.sql import Session, SQLDatabase
from wolfsgi.wsgi.rendering import formats, responds

app.use(SQLDatabase("sqlite:///app.db"))


@app.resolver.router.register("/heroes")
@responds(formats.JSON)
@ondemand
def heroes(sqlsession: Session):
    return [hero.model_dump() for hero in sqlsession.exec(select(Hero))]
```

The SQL session is committed in `Phase.COMMIT`: not after an error, a `HTTPError`
included.

It works with `wolfsgi.wsgi`, and in the `def` views of `wolfsgi.asgi`.

## In the async views

`wolfsgi.sql.asyncio` is for the `async def` views of
[`wolfsgi.asgi`](https://github.com/WolfSGI/wolfsgi/blob/main/asgi/README.md). The
models are the same. It needs the `asyncio` extra, and an async driver such as
`aiosqlite` or `asyncpg`.

```python
from sqlmodel import select
from wolfsgi.asgi.decorators import ondemand, responds
from wolfsgi.core import formats
from wolfsgi.sql.asyncio import AsyncSession, AsyncSQLDatabase

app.use(AsyncSQLDatabase("sqlite+aiosqlite:///app.db"))


@app.resolver.router.register("/heroes")
@responds(formats.JSON)
@ondemand
async def heroes(sqlsession: AsyncSession):
    found = await sqlsession.exec(select(Hero))
    return [hero.model_dump() for hero in found]
```

As with the sync one, the SQL session is committed in `Phase.COMMIT`: not after an
error, a `HTTPError` included. If the SQL commit fails, the client receives a
500.

What differs:

- **A relation has to be loaded by the query**, with `selectinload` for
  instance. Reading it later is an error: an attribute can't be awaited.
- **The objects are still readable after the SQL commit**
  (`expire_on_commit=False`): their values are those they had. A value set by a
  trigger of the database needs a `refresh`.
- **An SQL session does one thing at a time**: no `asyncio.gather` with the same
  one.
- **A request keeps its connection until its services are closed**, as with
  the sync one. Here many requests wait at the same time: the size of the pool, 15
  by default, limits those that use the SQL session, if only to find their user.
  `AsyncSQLDatabase(url, pool_size=50)` allows more.
- The tables are created by the lifespan of the server, and the connections
  closed by it.

A `def` view can't await: it uses the `Session` of `wolfsgi.sql`. Both can be
installed on the same database, but they are two SQL sessions, each one with its
own connection and its own SQL commit. A request that needs a single one has to
choose.

## Two databases, all or nothing

Two `SQLDatabase` are two SQL commits: if the second one fails, the first one is
already saved. To save both or none, leave their commit to the `transaction`
module, with [zope.sqlalchemy](https://pypi.org/project/zope.sqlalchemy/).
`wolfsgi.sql` doesn't install them.

`SQLDatabase` registers its SQL session under `Session`, and commits it. This
one has a type for each database, and doesn't commit:

```python
from contextlib import contextmanager
from sqlalchemy.orm import registry
from sqlmodel import Field, SQLModel
from transaction import TransactionManager
from wolfsgi.sql import Session, SQLDatabase
from zope.sqlalchemy import register


class JoinedDatabase(SQLDatabase):

    def __init__(self, session_type, url, **options):
        super().__init__(url, **options)
        self.session_type = session_type

    def install(self, app):
        app.services.register_factory(self.session_type, self.sqlsession)
        app.events.lifecycle.on_init.connect(self.initialize)

    # Neither `@closing` nor `commit`: the middleware does it.
    @contextmanager
    def sqlsession(self, svcs_container):
        manager = svcs_container.get(TransactionManager)
        with self.session_type(
                self.engine, close_resets_only=False, twophase=True) as session:
            register(session, transaction_manager=manager, keep_session=True)
            yield session


class ShopSession(Session):
    pass


class StockSession(Session):
    pass


# Each database has its own tables, hence its own registry.
shop_tables, stock_tables = registry(), registry()


class ShopModel(SQLModel, registry=shop_tables):
    pass


class StockModel(SQLModel, registry=stock_tables):
    pass


class Order(ShopModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    book: str


class Removal(StockModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    book: str
```

`TransactionManager` is given by a middleware, which commits its transaction once
the view has answered: copy `TransactionMiddleware` from
[the ZODB example](https://github.com/WolfSGI/wolfsgi/blob/main/examples/wsgi/zodb/middleware.py).

```python
from wolfsgi.core.resolvers.routing import RouteResolver
from wolfsgi.wsgi import Application, Response

app = Application(
    resolver=RouteResolver(), middlewares=[TransactionMiddleware()])
app.use(
    JoinedDatabase(
        ShopSession, "postgresql+psycopg://localhost/shop",
        registries=[shop_tables]),
    JoinedDatabase(
        StockSession, "postgresql+psycopg://localhost/stock",
        registries=[stock_tables]),
)


@app.resolver.router.register("/order", methods=["POST"])
def order(request):
    request.get(ShopSession).add(Order(book="Dune"))
    request.get(StockSession).add(Removal(book="Dune"))
    return Response(201)
```

- **`twophase=True` is required with two SQL databases.** Without it, each one is
  committed in turn, and the first one remains if the second one fails.
- **A refusal is hidden by its consequence.** The error in the logs is
  "prepared transaction ... does not exist": its cause is above it, in the same
  traceback.
- **If a server stops between the two steps**, PostgreSQL keeps the prepared
  transaction and its locks. It is in `pg_prepared_xacts`, until someone commits
  it or cancels it.
- **The databases have to support it.** PostgreSQL refuses it by default: set
  `max_prepared_transactions` above 0. SQLite can't do it.
- **With the ZODB and a single SQL database, it is not needed**:
  `zope.sqlalchemy` commits the SQL session last, once the ZODB is ready. If it is
  SQLite, put the `yield` in a `try`, with `session.rollback()` in its `finally`:
  a refused transaction would otherwise be committed by the next request.
- **What is written in raw SQL has to be declared**, by calling
  `zope.sqlalchemy.mark_changed(session)` after the query. It is otherwise lost,
  without an error.
- **These SQL sessions can't be used once the view has answered**, by a service
  that is being closed for example: the transaction is over.
- The mails stay in `Phase.AFTER_COMMIT`: they are not sent if the transaction
  can't be committed.
