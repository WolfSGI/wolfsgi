from kettu.exceptions import HTTPError
from wolfsgi.core.hosts import BaseTrustedHosts
from wolfsgi.wsgi.nodes import Node
from wolfsgi.wsgi.request import Request
from wolfsgi.wsgi.types import WSGICallable, WSGIEnviron


class TrustedHosts(BaseTrustedHosts, Node):

    def resolve(self, environ: WSGIEnviron) -> WSGICallable:
        # A malformed host is a 400 too: see `Node`.
        if not self.is_trusted(Request(environ).domain):
            raise HTTPError(400, "Host is not trusted.")
        return self.app
