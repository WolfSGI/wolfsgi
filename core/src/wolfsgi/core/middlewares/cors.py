import structlog
from dataclasses import dataclass
from kettu.cors import CORSPolicy
from kettu.response import ResponseHeaders


logger = structlog.get_logger("wolfsgi.core.middlewares.cors")


@dataclass(kw_only=True)
class BaseCORS:
    """Let the scripts of another site read the responses, errors included.

    It should be the first middleware: the errors of those before it, when
    they don't call it, have no such headers.
    """
    policy: CORSPolicy

    def set_missing_headers(self, headers: ResponseHeaders):
        """Without them, the browser hides the response from the script."""
        for name, value in self.policy.headers():
            headers.setdefault(name, value)

    def preflight(self, request):
        """The answer to an OPTIONS, even if a route has this method."""
        logger.debug("Cors policy crafting preflight response.")
        headers = request.headers
        return request.response_cls(200, headers=list(self.policy.preflight(
            origin=headers.origin,
            acr_method=headers.access_control_request_method,
            acr_headers=headers.access_control_request_headers)))
