import asyncio
from http_session import Session, SessionData, Store
from http_session.aio import AsyncStore, ThreadedStore
from wolfsgi.core.middlewares.session import BaseHTTPSession


class RequestSession(Session):
    """The HTTP session of a request, that an async view can wait for.

    `await request.aget(Session)` reads it without blocking the event loop.
    """

    def __init__(self, sid: str, store, awaited: AsyncStore, new: bool):
        super().__init__(sid, store, new=new)
        self.awaited = awaited
        self.loop = asyncio.get_running_loop()

    async def load(self) -> None:
        if self._data is None:
            self._data = (
                {} if self.new else await self.awaited.get(self.sid) or {})

    @property
    def data(self) -> SessionData:
        if self._data is None and self.store is self.awaited:
            if asyncio._get_running_loop() is not None:
                raise RuntimeError("Use `await request.aget(Session)`.")
            # A sync view: its thread waits.
            asyncio.run_coroutine_threadsafe(self.load(), self.loop).result()
        return super().data


class HTTPSession(BaseHTTPSession):
    """The HTTP session of wolf, around an async handler.

    The store is an `AsyncStore`, or one of http_session: it then runs in a
    thread.
    """
    store: Store | AsyncStore

    def __post_init__(self):
        super().__post_init__()
        self.awaited = (
            self.store if isinstance(self.store, AsyncStore)
            else ThreadedStore(self.store))

    def load(self, request) -> tuple[RequestSession, str]:
        sid = self.get_known_id(request)
        new = sid is None
        if new:
            sid = self.manager.generate_id()
        return RequestSession(sid, self.store, self.awaited, new=new), sid

    async def save(
            self, request, response, session: RequestSession, sid: str
    ) -> None:
        if session.new and self.save_new_empty:
            session.save()

        if session.modified:
            await session.load()  # `save` doesn't need the data to be read.
            await self.awaited.set(session.sid, session.data)
            if session.sid != sid and await self.awaited.get(sid):
                # It was renewed: the previous one must not be used again.
                await self.awaited.delete(sid)
        elif session.accessed and not session.new:
            await self.awaited.touch(session.sid)
        else:
            return

        self.set_cookie(request, response, session)

    def __call__(self, handler):
        async def http_session_middleware(request, *args, **kwargs):
            session, sid = self.load(request)
            request.services.register_local_value(Session, session)
            response = await handler(request, *args, **kwargs)
            await self.save(request, response, session, sid)
            return response

        return http_session_middleware
