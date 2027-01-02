import colander
import deform
from authsources.authenticator import Authenticator
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.services.flash import SessionMessages
from wolfsgi.core.resolvers.traject import ViewRegistry
from wolfsgi.form import Form, trigger


registry = ViewRegistry()


class LoginSchema(colander.Schema):

    username = colander.SchemaNode(
        colander.String(),
        title="Name"
    )

    password = colander.SchemaNode(
        colander.String(),
        title="Password",
        widget=deform.widget.PasswordWidget()
    )


@registry.register(Application, '/login', name="login")
class Login(Form):

    def get_schema(self, request, *, context=None):
        return LoginSchema()

    @trigger(name='login', title='Login')
    def login(self, request, data, *, context):
        form = self.get_form(request, context=context)
        appstruct = form.validate(data)
        authenticator = request.get(Authenticator)
        source_id, user = authenticator.challenge(request, appstruct)

        flash = request.get(SessionMessages)
        if user is None:
            flash.add('Login failed.', type="danger")
            return form.render()

        authenticator.remember(request, source_id, user)
        flash.add('Logged in.', type="success")
        return Response.redirect(request.application_uri)


@registry.register(Application, '/logout', name="logout")
def logout(request, *, context: Application):
    request.get(Authenticator).forget(request)
    request.get(SessionMessages).add('Logged out.', type="warning")
    return Response.redirect(request.application_uri)
