from contextlib import AbstractContextManager
from inspect import isasyncgenfunction, iscoroutinefunction, unwrap
from traceback import format_exception
from wolfsgi.core import container
from wolfsgi.core.container import TOLD, logger, phase_of
from wolfsgi.asgi.threads import CLOSING, run_in


class RequestContainer(container.RequestContainer):
    """The phases of wolf, for the async services as well as the others.

    A sync service is closed in a thread: a SQL commit would block the loop.
    """

    def needs_loop(self, svc_type) -> bool:
        """Whether a service has to be awaited, the first time."""
        if svc_type in self or svc_type not in self.registry:
            return False
        factory = self.registry.get_registered_service_for(svc_type).factory
        # An async context manager wraps an async generator.
        return iscoroutinefunction(factory) or isasyncgenfunction(
            unwrap(factory))

    async def aclose(self, exc_type=None, exc_val=None, exc_tb=None) -> None:
        """The same as `close`, awaited. See `wolfsgi.core.container`."""
        failure = None

        while self._on_close:
            service, manager = self._on_close.pop(self._next_to_close())
            error = (None, None, None)
            if phase_of(service) in TOLD or not service.suppress_context_exit:
                error = (exc_type, exc_val, exc_tb)
            try:
                if isinstance(manager, AbstractContextManager):
                    await run_in(CLOSING, manager.__exit__, *error)
                else:
                    await manager.__aexit__(*error)
            except BaseException as err:
                # A cancellation too: the next services still have to be told.
                logger.critical(
                    "A service failed while closing.",
                    service=service.name,
                    exception="".join(format_exception(err)).rstrip())
                if exc_val is None:
                    failure = err
                    exc_type, exc_val, exc_tb = (
                        type(err), err, err.__traceback__)

        await super().aclose()  # For the rest: nothing is left to fail.
        if failure is not None:
            raise failure
