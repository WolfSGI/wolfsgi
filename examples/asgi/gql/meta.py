from cross_web import HTTPException
from strawberry.http import GraphQLHTTPResponse
from strawberry.http.async_base_view import AsyncBaseHTTPView
from strawberry.http.ides import GraphQL_IDE
from strawberry.http.typevars import Context, RootValue
from strawberry.schema.base import BaseSchema
from wolfsgi.asgi import Request, Response
from wolfsgi.sql.asyncio import AsyncSession
from .cross import WolfHTTPRequestAdapter
from .database import Database


def no_websocket(self, *args):
    raise NotImplementedError("This example has no subscription.")


class GraphQLView(
    AsyncBaseHTTPView[
        Request, Response, Response, Request, Response, Context, RootValue],
):
    schema: BaseSchema
    graphql_ide: GraphQL_IDE | None = "graphiql"
    allow_queries_via_get: bool = True
    multipart_uploads_enabled: bool = False
    request_adapter_class = WolfHTTPRequestAdapter

    async def get_context(
            self, request: Request, response: Response) -> Context:
        return {
            "request": request,
            "response": response,
            "database": Database(await request.aget(AsyncSession)),
        }

    async def get_root_value(self, request: Request) -> RootValue | None:
        return None

    async def get_sub_response(self, request: Request) -> Response:
        return Response(200)

    def create_response(
        self,
        response_data: GraphQLHTTPResponse | list[GraphQLHTTPResponse],
        sub_response: Response,
    ) -> Response:
        return sub_response.json(response_data)

    async def render_graphql_ide(self, request: Request) -> Response:
        return Response.html(self.graphql_ide_html)

    # strawberry wants them all, for the subscriptions.

    def is_websocket_request(self, request: Request) -> bool:
        return False

    pick_websocket_subprotocol = no_websocket
    create_websocket_response = no_websocket
    get_websocket_headers = no_websocket
    reject_websocket = no_websocket

    async def __call__(self, request) -> Response:
        try:
            return await self.run(request=request)
        except HTTPException as exc:
            return Response(
                exc.status_code,
                body=exc.reason,
                headers={"Content-Type": "text/plain"}
            )
