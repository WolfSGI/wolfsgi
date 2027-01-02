import jsonschema_colander.types
from authsources.authenticator import Authenticator
from authsources.protocols import Challenge
from wolfsgi.core.resolvers.routing import Router
from wolfsgi.wsgi.services.flash import SessionMessages
from wolfsgi.wsgi import Response
from wolfsgi.form import Form, trigger


routes = Router()


@routes.register('/login')
class Login(Form):

    def get_schema(self, request, *, context=None):
        """The source describes the credentials that it needs."""
        source = request.get(Authenticator).sources["sql"]
        action = source.bind(request=request)[Challenge]
        return jsonschema_colander.types.Object.from_json(action.schema)()

    @trigger(name='login', title='Login')
    def save(self, request, data, *, context):
        form = self.get_form(request, context=context)
        appstruct = form.validate(data)
        authenticator = request.get(Authenticator)
        source_id, user = authenticator.challenge(request, appstruct)

        flash = request.get(SessionMessages)
        if user is not None:
            authenticator.remember(request, source_id, user)
            flash.add('Logged in.', type="success")
            return Response.redirect(request.application_uri)

        # Login failed.
        flash.add('Login failed.', type="danger")
        return form.render()


@routes.register('/logout')
def logout(request):
    authenticator = request.get(Authenticator)
    authenticator.forget(request)
    flash = request.get(SessionMessages)
    flash.add('Logged out.', type="warning")
    return Response.redirect(request.application_uri)
