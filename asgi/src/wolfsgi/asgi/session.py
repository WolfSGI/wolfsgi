import asyncio
from http_session import Session, SessionData, Store
from http_session.aio import AsyncSession, AsyncStore, ThreadedStore
from wolfsgi.core.middlewares.session import BaseHTTPSession


class RequestSession(AsyncSession):
    """The HTTP session of a request, that an async view can wait for.

    `await request.aget(Session)` reads it without blocking the event loop.
    """

    def __init__(
            self, sid: str, store: AsyncStore, new: bool = False,
            blocking: Store | None = None):
        super().__init__(sid, store, new=new)
        self.blocking = blocking  # The store itself, if it is not async.
        self.loop = asyncio.get_running_loop()

    @property
    def data(self) -> SessionData:
        if self._data is None:
            if self.blocking is not None:
                self._data = (
                    {} if self.new else self.blocking.get(self.sid) or {})
            elif asyncio._get_running_loop() is not None:
                raise RuntimeError("Use `await request.aget(Session)`.")
            else:
                # A sync view: its thread waits.
                asyncio.run_coroutine_threadsafe(
                    self.load(), self.loop).result()
        return super().data


class HTTPSession(BaseHTTPSession):
    """The HTTP session of wolf, around an async handler.

    The store is an `AsyncStore`, or one of http_session: it then runs in a
    thread.
    """
    store: Store | AsyncStore

    def __post_init__(self):
        super().__post_init__()
        if isinstance(self.store, AsyncStore):
            self.awaited, self.blocking = self.store, None
        else:
            self.awaited, self.blocking = ThreadedStore(self.store), self.store

    def load(self, request) -> RequestSession:
        sid = self.get_known_id(request)
        return RequestSession(
            sid or self.manager.generate_id(), self.awaited, new=sid is None,
            blocking=self.blocking)

    async def save(self, request, response, session: RequestSession) -> None:
        if session.new and self.save_new_empty:
            session.save()

        if session.modified or (session.accessed and not session.new):
            await session.persist()
            self.set_cookie(request, response, session)

    def __call__(self, handler):
        async def http_session_middleware(request, *args, **kwargs):
            session = self.load(request)
            request.services.register_local_value(Session, session)
            response = await handler(request, *args, **kwargs)
            await self.save(request, response, session)
            return response

        return http_session_middleware
