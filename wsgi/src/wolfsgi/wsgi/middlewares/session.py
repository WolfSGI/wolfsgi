from http_session import Session
from wolfsgi.core.abc.request import RequestProtocol
from wolfsgi.core.abc.response import ResponseProtocol
from wolfsgi.core.middlewares.session import BaseHTTPSession


class HTTPSession(BaseHTTPSession):
    """Give a HTTP session to each request, around a sync handler."""

    def __call__(self, handler):
        def http_session_middleware(
                request: RequestProtocol, *args, **kwargs
        ) -> ResponseProtocol:
            session = self.manager.make_session(
                self.get_signed_id(request),
                self.manager.session_factory, self.store)
            request.services.register_local_value(Session, session)
            response = handler(request, *args, **kwargs)

            if session.new and self.save_new_empty:
                session.save()
            if session.persist():
                # Not if it is unused, or new and empty.
                self.set_cookie(request, response, session)
            return response

        return http_session_middleware
