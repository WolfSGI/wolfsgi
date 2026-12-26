"""What blocks runs in a thread, what is async runs in the event loop."""
import asyncio
from collections.abc import Callable
from concurrent.futures import Executor, ThreadPoolExecutor
from contextvars import copy_context
from functools import partial
from inspect import iscoroutinefunction


# A view can wait for a connection that only the end of another request gives
# back, or for an async service that needs a thread. With the same threads for
# all of them, they would wait for each other.
VIEWS = ThreadPoolExecutor(40, thread_name_prefix="wolf_view")
CLOSING = ThreadPoolExecutor(thread_name_prefix="wolf_closing")


async def in_thread(func: Callable, /, *args, **kwargs):
    """The threads of asyncio, for what is neither a view nor a closing."""
    return await run_in(None, func, *args, **kwargs)


async def run_in(
        executor: Executor | None, func: Callable, /, *args, **kwargs):
    """Call a function that blocks, and always wait for its end.

    A thread can't be interrupted. If the request is cancelled meanwhile, the
    services must not be closed while a view still uses them.
    """
    running = asyncio.get_running_loop().run_in_executor(
        executor, partial(copy_context().run, func, *args, **kwargs))
    try:
        return await asyncio.shield(running)
    except asyncio.CancelledError:
        await asyncio.wait((running,))
        raise


def is_async(func: Callable) -> bool:
    """An instance is a view too: its class tells how it is called."""
    return iscoroutinefunction(func) or iscoroutinefunction(
        getattr(func, "__call__", None))


def as_async(func: Callable) -> Callable:
    """A function to await, whatever the given one is.

    This is a middleware like another: it can end any `pipeline`.
    """
    if is_async(func):
        async def call(*args, **kwargs):
            return await func(*args, **kwargs)
    else:
        async def call(*args, **kwargs):
            return await run_in(VIEWS, func, *args, **kwargs)
    return call
