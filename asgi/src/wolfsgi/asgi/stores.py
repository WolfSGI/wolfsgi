"""Where the HTTP sessions are kept, for a store that is async.

It has the methods of a `Store` of http_session, awaited::

    client = redis.asyncio.Redis.from_pool(
        redis.asyncio.BlockingConnectionPool.from_url("redis://localhost"))
    HTTPSession(store=AsyncRedisStore(client, TTL=3600), secret=...)

A store of http_session can be used as it is: it runs in a thread. A store
that has nothing to wait for, in memory, can have async methods that never
wait: they need no thread.
"""
from abc import ABC, abstractmethod
from cromlech.marshallers import Marshaller, PickleMarshaller
from http_session import SessionData, Store
from wolfsgi.asgi.threads import in_thread


class AsyncStore(ABC):

    TTL: int | None = None

    @abstractmethod
    async def get(self, sid: str) -> SessionData | None:
        """What was saved, or nothing if it has expired."""

    @abstractmethod
    async def set(self, sid: str, session: SessionData) -> None:
        pass

    @abstractmethod
    async def delete(self, sid: str) -> None:
        pass

    async def touch(self, sid: str) -> None:
        """Extend the lifetime of a HTTP session that was only read."""


class ThreadedStore(AsyncStore):
    """A store of http_session, that blocks: a file, a server..."""

    def __init__(self, store: Store):
        self.store = store
        self.TTL = store.TTL

    async def get(self, sid):
        return await in_thread(self.store.get, sid)

    async def set(self, sid, session):
        await in_thread(self.store.set, sid, session)

    async def delete(self, sid):
        await in_thread(self.store.delete, sid)

    async def touch(self, sid):
        await in_thread(self.store.touch, sid)


class AsyncRedisStore(AsyncStore):
    """The store of http_session_redis, for a client of `redis.asyncio`.

    The keys and the content are the same: both can share a database.

    The default pool of the client refuses a request when all its connections
    are used. A `BlockingConnectionPool` lets it wait for one.
    """

    def __init__(
            self,
            client,
            TTL: int,
            prefix: str = "session:",
            marshaller: type[Marshaller] = PickleMarshaller
    ):
        self.client = client
        self.TTL = TTL  # In seconds. 0: no expiration.
        self.prefix = prefix
        self.marshaller = marshaller

    async def get(self, sid):
        data = await self.client.get(self.prefix + sid)
        return None if data is None else self.marshaller.loads(data)

    async def set(self, sid, session):
        await self.client.set(
            self.prefix + sid, self.marshaller.dumps(session),
            ex=self.TTL or None)

    async def delete(self, sid):
        await self.client.delete(self.prefix + sid)

    async def touch(self, sid):
        if self.TTL:
            await self.client.expire(self.prefix + sid, self.TTL)
