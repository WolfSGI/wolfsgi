import asyncio
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession


class Database:
    """The SQL session of a request, for resolvers that run together.

    strawberry executes the neighbour fields of a query at the same time, and
    those of each item of a list too. An `AsyncSession` is not made for this:
    when the first query still waits for a connection, the second one fails.
    With a connection already open it may work, which hides the mistake. Here,
    each query waits for its turn.

    The resolvers only use the SQL session through this class.
    """

    def __init__(self, sqlsession: AsyncSession):
        self.sqlsession = sqlsession
        self.turn = asyncio.Lock()

    async def find(self, statement) -> list:
        async with self.turn:
            return (await self.sqlsession.exec(statement)).all()

    async def get(self, model: type[SQLModel], id: int) -> SQLModel | None:
        async with self.turn:
            return await self.sqlsession.get(model, id)

    async def add(self, item: SQLModel) -> None:
        """wolfsgi.sql commits the SQL session once the request succeeded.

        The answer to a refused mutation is a success too, with an error in it:
        only this savepoint is cancelled, not the whole SQL session.
        """
        async with self.turn:
            async with self.sqlsession.begin_nested():
                self.sqlsession.add(item)
