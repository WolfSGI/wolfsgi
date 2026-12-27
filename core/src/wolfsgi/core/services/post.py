import structlog
from collections import deque
from io import IOBase
from pathlib import Path
from typing import Protocol
from contextlib import contextmanager
from collections.abc import Iterable, Iterator, Mapping
from email.message import Message
from mailbox import Maildir
from wolfsgi.core.container import Phase, closing
from wolfsgi.core.pluggability import Installable


logger = structlog.get_logger("wolfsgi.core.services.post")


# The name of each file, then its path or a binary file.
type Files = Mapping[str, str | Path | IOBase]


class MessageFactory(Protocol):
    """What creates the messages, like `postrider.create_message`."""

    def __call__(
            self,
            origin: str,
            targets: Iterable[str],
            subject: str,
            text: str,
            html: str | None = None,
            files: Files | None = None
    ) -> Message:
        ...


class Mailman(deque[Message]):
    """The messages of a request. `create_message` makes those of `post`."""

    def __init__(self, create_message: MessageFactory):
        super().__init__()
        self.create_message = create_message

    def post(
            self,
            origin: str,
            targets: Iterable[str],
            subject: str,
            text: str,
            html: str | None = None,
            files: Files | None = None
    ) -> Message:
        """The message can be changed or removed until the request ends."""
        message = self.create_message(
            origin, targets, subject, text, html=html, files=files)
        self.append(message)
        return message


class PostOffice(Installable):
    mailbox: Maildir

    def __init__(self, path: Path, create_message: MessageFactory):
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
