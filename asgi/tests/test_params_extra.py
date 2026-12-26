import asyncio
import httpx
import pytest
from wolfsgi.asgi import Application, Request, Response
from wolfsgi.asgi.decorators import ondemand
from wolfsgi.core.resolvers import Extra, Params


class Named:
    def __init__(self, name):
        self.name = name


async def async_factory(svcs_container):
    return Named(svcs_container.get(Params)["name"])


def sync_factory(svcs_container):
    return Named(svcs_container.get(Params)["name"])


@ondemand
async def async_view(
        request: Request, params: Params, extra: Extra, named: Named):
    assert params is request.params
    assert extra is request.extra
    return Response(200, f"{params['name']} {named.name}")


@ondemand
def sync_view(request: Request, params: Params, extra: Extra, named: Named):
    assert params is request.params
    assert extra is request.extra
    return Response(200, f"{params['name']} {named.name}")


@pytest.mark.parametrize("factory", (async_factory, sync_factory))
@pytest.mark.parametrize("view", (async_view, sync_view))
def test_ondemand(view, factory):
    app = Application()
    app.services.register_factory(Named, factory)
    app.resolver.router.register("/{name}")(view)

    async def main():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
                transport=transport, base_url="http://test") as client:
            return await client.get("/zorro")

    assert asyncio.run(main()).text == "zorro zorro"


class OwnParams(Params):
    pass


def own_params(svcs_container):
    request = svcs_container.get(Request)
    request.params = OwnParams(request.params)
    return request.params


@pytest.mark.parametrize("view", (async_view, sync_view))
def test_own_factory(view):
    app = Application()
    app.services.register_factory(Params, own_params)
    app.services.register_factory(Named, async_factory)

    def checked(handler):
        async def middleware(request):
            response = await handler(request)
            assert type(request.params) is OwnParams
            return response
        return middleware

    app.middlewares += (checked,)
    app.resolver.router.register("/{name}")(view)

    async def main():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
                transport=transport, base_url="http://test") as client:
            return await client.get("/zorro")

    assert asyncio.run(main()).text == "zorro zorro"
