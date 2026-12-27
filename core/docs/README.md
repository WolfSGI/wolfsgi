# Documentation of wolfsgi.core

What the applications of wolf share, on a WSGI or an ASGI server.

1. [Resolvers](resolvers.md): finding the view, from the path, the request or the
   object, and the URL of a view.
2. [Services](services.md): the container, the closing phases, writing a
   component, the mails and the translations.
3. [Formats](formats.md): what a view returns, in JSON, in CSV, or in a format
   of yours.

Start with `RouteResolver`, then the services. The request, the responses and
the middlewares depend on the server: see
[wolfsgi.wsgi](../../wsgi/docs/README.md) or
[wolfsgi.asgi](../../asgi/README.md).

## The ideas behind wolf

- **Everything is explicit.** There is no global application, no
  configuration file, and no module that is scanned. You create the objects
  and give them to each other.
- **The request leads to everything.** A view receives it, and
  `request.get(Something)` gives the service of this class. A class is the
  name of a service.
- **An answer is not a failure.** A returned `Response` is an answer, even a
  400: the work of the view is saved. A raised `HTTPError` is a failure:
  nothing is.
- **What can be merged is merged with `|`.** Routers, registries of views,
  interfaces: each module of an application can have its own.
- **The mistakes of the developer are not guarded against.** At most, a
  warning is logged. The mistakes of the client are always handled.

## About the examples

The examples of a page follow each other, as a single module, and they are
executed by the tests. They need an application: that of `wolfsgi.wsgi`, with
the `TestApp` of [WebTest](https://docs.pylonsproject.org/projects/webtest/),
that calls it without a server. With `wolfsgi.asgi`, what they import from
`wolfsgi.core` is the same.
