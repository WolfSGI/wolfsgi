import svcs
import structlog
from dataclasses import dataclass, field
from wolfsgi.core.errors import DEFAULTS, ErrorHandlers, Handler
from wolfsgi.core.events import Events
from wolfsgi.core.pipeline import Wrapper, chain_wrap
from wolfsgi.core.pluggability import Installable
from wolfsgi.core.request import BaseRequest
from wolfsgi.core.resolvers import Extra, Params, URIResolver
from wolfsgi.core.utils import immutable_cached_property


logger = structlog.get_logger("wolfsgi.core.application")


# An application is only equal to itself, and can be the key of a dict.
@dataclass(kw_only=True, repr=False, eq=False)
class BaseApplication:
    """What an application is made of, whatever the server that calls it."""
    resolver: URIResolver
    request_cls: type[BaseRequest]
    events: Events = field(default_factory=Events)
    services: svcs.Registry = field(default_factory=svcs.Registry)
    middlewares: tuple[Wrapper, ...] = field(default_factory=tuple)
    errors: ErrorHandlers = field(default_factory=ErrorHandlers)

    def __post_init__(self):
        self.services.register_value(BaseApplication, self)
        self.services.register_value(URIResolver, self.resolver)
        self.services.register_factory(Params, Params)
        self.services.register_factory(Extra, Extra)

    def find_handler(self, error: Exception) -> Handler | None:
        """What answers to an expected error. The others have no handler here.

        All those of the application come before the ones of wolf.
        """
        return self.errors.find(error) or DEFAULTS.find(error)

    def use(self, *components: Installable):
        logger.info(f"Installing new components on {self}.")
        for component in components:
            logger.info(f"Installing {component}.")
            component.install(self)

    @immutable_cached_property
    def endpoint(self):
        return chain_wrap(
            self.middlewares,
            self.resolver.resolve
        )
