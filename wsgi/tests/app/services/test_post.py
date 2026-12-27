import pytest
from email.message import EmailMessage
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from kettu.exceptions import HTTPError
from wolfsgi.wsgi import Application, Response
from wolfsgi.core.services.post import Mailman, PostOffice


def create_message(origin, targets, subject, text, html=None, files=None):
    message = EmailMessage()
    message["Subject"] = subject
    return message


def test_mailman():
    """What `post` receives is for the function that creates the messages."""
    factory = Mock()
    mailman = Mailman(factory)
    assert len(mailman) == 0
    files = {"a.txt": "/a.txt"}
    message = mailman.post(
        "me@test.com", ["you@test.com"], "My subject", "A text.",
        html="<p>A text.</p>", files=files)
    factory.assert_called_once_with(
        "me@test.com", ["you@test.com"], "My subject", "A text.",
        html="<p>A text.</p>", files=files)
    assert message is factory.return_value
    assert list(mailman) == [message]


def test_mailman_remove():
    """Even among messages with the same content."""
    mailman = Mailman(create_message)
    first, second = [
        mailman.post("me@test.com", ["you@test.com"], "My subject", "A text.")
        for _ in range(2)]
    mailman.remove(second)
    remaining, = mailman
    assert remaining is first


@pytest.mark.parametrize("error, status, sent", [
    (None, "200 OK", 1),
    (RuntimeError("A mistake."), "500 Internal Server Error", 0),
    (HTTPError(400), "400 Bad Request", 0),
])
def test_post_office(tmp_path, error, status, sent):
    def view(request):
        request.get(Mailman).post(
            "me@test.com", ["you@test.com"], "My subject", "A text.")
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
        request.get(Mailman).post(
            "me@test.com", ["you@test.com"], "My subject", "A text.")
        return Response(200)

    app = Application(resolver=Mock(resolve=view))
    office = PostOffice(tmp_path / "mail", create_message)
    office.mailbox.add = Mock(side_effect=OSError("No space left."))
    app.use(office)

    start_response = Mock()
    app(EnvironBuilder.blank("/").environ, start_response)
    assert start_response.call_args.args[0] == "500 Internal Server Error"
