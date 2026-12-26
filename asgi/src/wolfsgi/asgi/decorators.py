import wrapt
from inspect import Parameter, Signature, iscoroutinefunction
from wolfsgi.core import decorators
from wolfsgi.core.decorators import Answer, find_dependencies


def responds(format, /, *, status=200, responses=None, **options):
    """The `responds` of wolf, for any kind of view."""
    answer = Answer(format(**options), status, responses)

    def answering(wrapped, instance, args, kwargs):
        return answer.make(args[0], wrapped(*args, **kwargs))

    async def async_answering(wrapped, instance, args, kwargs):
        return answer.make(args[0], await wrapped(*args, **kwargs))

    return lambda view: answer.decorate(
        view, async_answering if iscoroutinefunction(view) else answering)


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
