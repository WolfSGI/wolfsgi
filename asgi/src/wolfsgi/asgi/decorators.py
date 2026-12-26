import wrapt
from inspect import Parameter, Signature, iscoroutinefunction
from wolfsgi.core import decorators
from wolfsgi.core.decorators import find_dependencies, json_response


def json(func):
    """A dict or a list becomes a JSON response, for any kind of view."""
    if not iscoroutinefunction(func):
        return decorators.json(func)

    @wrapt.decorator
    async def render(wrapped, instance, args, kwargs):
        return json_response(args[0], await wrapped(*args, **kwargs))

    return render(func)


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
