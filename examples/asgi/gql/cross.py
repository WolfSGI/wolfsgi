from cross_web.request._base import AsyncHTTPRequestAdapter, FormData
from kettu.datastructures import Data
from wolfsgi.core.resolvers import Params


class WolfHTTPRequestAdapter(AsyncHTTPRequestAdapter):

    def __init__(self, request) -> None:
        self.request = request

    @property
    def query_params(self):
        # The first value of each parameter.
        query = self.request.query
        return {name: query.get(name) for name in query}

    @property
    def path_params(self):
        return self.request.get(Params, default={})

    @property
    def method(self):
        return self.request.method

    @property
    def headers(self):
        # The names are in lower case.
        return self.request.headers.merged

    @property
    def content_type(self):
        return self.request.headers.get("Content-Type")

    @property
    def url(self) -> str:
        return self.request.uri()

    @property
    def cookies(self):
        return {
            name: str(cookie)
            for name, cookie in self.request.cookies.items()
        }

    async def get_body(self) -> bytes:
        return b"".join([chunk async for chunk in self.request.body])

    async def get_form_data(self) -> FormData:
        data = await self.request.aget(Data)
        return FormData(files=data.form, form=data.form)
