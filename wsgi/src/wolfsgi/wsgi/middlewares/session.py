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
            sid = self.get_known_id(request)
            new = sid is None
            if new:
                sid = self.manager.generate_id()

            session: Session = self.manager.session_factory(
                sid, self.manager.store, new=new
            )
            request.services.register_local_value(Session, session)
            response = handler(request, *args, **kwargs)

            if session.new and self.save_new_empty:
                session.save()

            if session.modified:
                session.persist()
                if session.sid != sid and self.store.get(sid):
                    # It was renewed: the previous one must not be used again.
                    # Some stores fail to delete what they don't have.
                    self.store.delete(sid)
            elif session.accessed and not session.new:
                # Nothing to save: only its lifetime is extended, like that of
                # the cookie.
                self.store.touch(session.sid)
            else:
                # Unused, or new and empty: the cookie is not extended either.
                return response

            self.set_cookie(request, response, session)
            return response

        return http_session_middleware
