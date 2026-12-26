# wolfsgi.core

What the applications of [wolf](../README.md) share, whatever
the server: the resolvers, the container of the services and its closing phases,
the components, the errors, the parsers of the body, the formats of the
responses.

It is installed by `wolfsgi.wsgi` or `wolfsgi.asgi`, and has no application of
its own. A component that has nothing to await only depends on this package, and
works with both: it asks for the `BaseApplication` and the `BaseRequest`.

Its [documentation](docs/README.md) is about the resolvers, the services and
the formats.
