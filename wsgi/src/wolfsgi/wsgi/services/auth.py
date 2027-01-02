import structlog
from authsources.authenticator import Authenticator
from authsources.identity import User
from authsources.protocols import Challenge, Getter, Preflight
from wolfsgi.core.services import auth
from wolfsgi.wsgi.request import Request


logger = structlog.get_logger("wolfsgi.wsgi.services.auth")


class BaseAuthenticator(auth.BaseAuthenticator):

    def install(self, application):
        application.services.register_value(Authenticator, self)
        application.services.register_factory(
            User,
            lambda svcs_container: self.identify(
                svcs_container.get(Request)
            )
        )

    def challenge(
            self, request: Request, credentials: dict
    ) -> tuple[str, User] | tuple[None, None]:
        for source_id, source in self.sources.items():
            if Challenge in source:
                bound = source.bind(request=request)
                action = bound.get(Challenge)
                user = action.challenge(credentials)
                if user is not None:
                    return source_id, user
        return None, None

    def identify(self, request) -> User | None:
        for source in self.sources.values():
            if Preflight in source:
                logger.info(f'Preflight found: {source.title}')
                action = source.bind(request=request)[Preflight]
                user = action.preflight(request)
                if user is not None:
                    logger.info(
                        f'Preflight user found by {source.title}: {user}.')
                    return user
                logger.info('Authentication preflight unsuccessful.')

        logger.info('Authentication initiated.')
        if (info := self.get_stored_info(request)) is not None:
            source = self.sources.get(info['source_id'])
            if source is None:
                # The HTTP session can be older than the current configuration.
                logger.warning(f"Source {info['source_id']} is unknown.")
            elif Getter in source:
                bound = source.bind(request=request)
                action = bound.get(Getter)
                user = action.get(info['user_id'])
                if user is not None:
                    logger.info(
                        f"Source {info['source_id']} found: {user}")
                    return user
            else:
                logger.warning(
                    f"Source {info['source_id']}: No getter action.")

        return None


class SessionAuthenticator(BaseAuthenticator, auth.SessionAuthenticator):
    """The user is remembered by the HTTP session."""
