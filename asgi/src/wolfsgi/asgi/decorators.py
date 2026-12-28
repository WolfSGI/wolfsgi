import wrapt
from inspect import Parameter, Signature, iscoroutinefunction
from wolfsgi.core import decorators
from wolfsgi.core.decorators import find_dependencies


class responds(decorators.responds):
    """The `responds` of wolf, for any kind of view."""

    def get_wrapper(self, view):
        if iscoroutinefunction(view):
            return self.async_answering
        return self.answering

    async def async_answering(self, wrapped, instance, args, kwargs):
        return self.make(args[0], await wrapped(*args, **kwargs))


def ondemand(func):
    """The `ondemand` of wolf. An async function can ask for async services."""
    if not iscoroutinefunction(func):
        return decorators.ondemand(func)

    signature = Signature.from_callable(func, eval_str=True)
    dependencies = tuple(find_dependencies(signature))

    @wrapt.decorator
    async def dispatch(wrapped, instance, args, kwargs):
        request = args[0]
        arguments = {
            name: value for name, value in kwargs.items()
            if name in signature.parameters}
        for name, type_, default in dependencies:
            if name not in arguments:
                options = (
                    {} if default is Parameter.empty else {"default": default})
                arguments[name] = await request.aget(type_, **options)
        return await wrapped(**arguments)

    return dispatch(func)
