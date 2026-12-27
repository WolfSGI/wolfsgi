import pytest
from email.message import EmailMessage
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from kettu.exceptions import HTTPError
from wolfsgi.wsgi import Application, Response
from wolfsgi.core.services.post import Mailman, PostOffice


def create_message(subject, text="Nothing."):
    message = EmailMessage()
    message["Subject"] = subject
    message.set_content(text)
    return message


def test_mailman():
    """What `post` receives is for the function that creates the messages."""
    mailman = Mailman(create_message)
    assert len(mailman) == 0
    mailman.post("My subject", text="This is some test")
    message, = mailman
    assert message["Subject"] == "My subject"
    assert message.get_content() == "This is some test\n"


@pytest.mark.parametrize("error, status, sent", [
    (None, "200 OK", 1),
    (RuntimeError("A mistake."), "500 Internal Server Error", 0),
    (HTTPError(400), "400 Bad Request", 0),
])
def test_post_office(tmp_path, error, status, sent):
    def view(request):
        request.get(Mailman).post("My subject")
        if error is not None:
            raise error
        return Response(200)

    app = Application(resolver=Mock(resolve=view))
    office = PostOffice(tmp_path / "mail", create_message)
    app.use(office)

    start_response = Mock()
    app(EnvironBuilder.blank("/").environ, start_response)
    assert start_response.call_args.args[0] == status
    assert [message["Subject"] for message in office.mailbox] == (
        ["My subject"] * sent)


def test_post_office_failure(tmp_path):
    """The client is told when the messages could not be sent."""
    def view(request):
        request.get(Mailman).post("My subject")
        return Response(200)

    app = Application(resolver=Mock(resolve=view))
    office = PostOffice(tmp_path / "mail", create_message)
    office.mailbox.add = Mock(side_effect=OSError("No space left."))
    app.use(office)

    start_response = Mock()
    app(EnvironBuilder.blank("/").environ, start_response)
    assert start_response.call_args.args[0] == "500 Internal Server Error"
