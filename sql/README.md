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
