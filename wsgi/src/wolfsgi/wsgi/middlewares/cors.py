from kettu.exceptions import HTTPError
from kettu.response import ResponseHeaders
from wolfsgi.core.abc.request import RequestProtocol
from wolfsgi.core.abc.response import ResponseProtocol
from wolfsgi.core.errors import ERROR_HEADERS
from wolfsgi.core.middlewares.cors import BaseCORS


class CORS(BaseCORS):

    def __call__(self, handler):
        def cors_middleware(
                request: RequestProtocol, *args, **kwargs
        ) -> ResponseProtocol:
            if request.method == "OPTIONS":
                return self.preflight(request)
            # For the errors that the application turns into responses.
            request.environ[ERROR_HEADERS] = tuple(self.policy.headers())
            try:
                response = handler(request, *args, **kwargs)
            except HTTPError as exc:
                # Another middleware may answer in its place.
                exc.headers = ResponseHeaders(exc.headers).copy()
                self.set_missing_headers(exc.headers)
                raise
            self.set_missing_headers(response.headers)
            return response

        return cors_middleware
