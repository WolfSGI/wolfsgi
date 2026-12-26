"""What surrounds all the requests: the server tells when it starts and stops.

A mounted application is told too. The server only knows the outer one.
"""
import asyncio
import structlog
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from wolfsgi.asgi.types import ASGICallable, Message, Receive, Scope, Send


logger = structlog.get_logger("wolfsgi.asgi.lifespan")


async def serve_lifespan(
        receive: Receive,
        send: Send,
        start: Callable[[], Awaitable[None]],
        stop: Callable[[], Awaitable[None]]
) -> None:
    """Answer the server. It refuses to start if `start` fails."""
    await receive()  # lifespan.startup
    try:
        await start()
    except Exception as err:
        logger.critical(err, exc_info=True)
        await stop()
        await send({"type": "lifespan.startup.failed", "message": repr(err)})
        return
    await send({"type": "lifespan.startup.complete"})
    await receive()  # lifespan.shutdown
    await stop()
    await send({"type": "lifespan.shutdown.complete"})


class Lifespan:
    """The lifespan of an application: here, we are its server.

    It has its own task, the same one from its start to its end: this is where
    it opens and closes what it needs.
    """

    def __init__(self, app: ASGICallable, scope: Scope):
        self.app = app
        # What the application keeps for its requests, apart from the others.
        self.state = {}
        self.error: Exception | None = None
        self.messages = asyncio.Queue()
        self.answers = asyncio.Queue()
        self.task = asyncio.create_task(
            self.run({**scope, "state": self.state}))

    async def run(self, scope: Scope) -> None:
        try:
            await self.app(scope, self.messages.get, self.answers.put)
        except Exception as err:
            self.error = err
        finally:
            self.answers.put_nowait(None)

    async def ask(self, kind: str) -> Message | None:
        """Its answer, or None if it stopped without any."""
        self.messages.put_nowait({"type": f"lifespan.{kind}"})
        return await self.answers.get()

    async def start(self) -> bool:
        """Whether it has a lifespan. Its failure is an error."""
        answer = await self.ask("startup")
        if answer is None:
            # The norm allows it: such an application raises any error.
            logger.info(
                "An application has no lifespan.",
                application=repr(self.app), error=repr(self.error))
            return False
        if answer["type"] == "lifespan.startup.failed":
            raise RuntimeError(
                f"{self.app!r} did not start: {answer.get('message', '')}")
        return True

    async def stop(self) -> None:
        answer = await self.ask("shutdown")
        if answer is None or answer["type"] == "lifespan.shutdown.failed":
            # The others still have to be stopped.
            logger.critical(
                "An application did not stop properly.",
                application=repr(self.app), error=repr(self.error),
                message=answer and answer.get("message"))
        self.task.cancel()  # Does nothing if it is finished.


@asynccontextmanager
async def running(app: ASGICallable) -> AsyncIterator[ASGICallable]:
    """Start an application, and stop it at the end, without any server.

    This is for the tests: see the README.
    """
    lifespan = Lifespan(app, {"type": "lifespan", "asgi": {"version": "3.0"}})
    is_started = await lifespan.start()
    try:
        yield app
    finally:
        if is_started:
            await lifespan.stop()
