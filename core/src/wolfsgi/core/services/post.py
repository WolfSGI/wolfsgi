import structlog
from collections import deque
from pathlib import Path
from contextlib import contextmanager
from collections.abc import Callable, Iterator
from email.message import Message
from mailbox import Maildir
from wolfsgi.core.container import Phase, closing
from wolfsgi.core.pluggability import Installable


logger = structlog.get_logger("wolfsgi.core.services.post")


class Mailman(deque[Message]):
    """The messages of a request. `create_message` makes those of `post`."""

    def __init__(self, create_message: Callable[..., Message]):
        super().__init__()
        self.create_message = create_message

    def post(self, *args, **kwargs):
        self.append(self.create_message(*args, **kwargs))


class PostOffice(Installable):
    mailbox: Maildir

    def __init__(self, path: Path, create_message: Callable[..., Message]):
        self.mailbox = Maildir(path)
        self.create_message = create_message

    def install(self, application):
        application.services.register_factory(Mailman, self.mailer)

    @closing(Phase.AFTER_COMMIT)
    @contextmanager
    def mailer(self) -> Iterator[Mailman]:
        mailman = Mailman(self.create_message)
        try:
            yield mailman
        except Exception:
            logger.error('PostOffice is aborting the email sending.')
            raise
        else:
            while mailman:
                message = mailman.popleft()
                self.mailbox.add(message)
        finally:
            mailman.clear()
