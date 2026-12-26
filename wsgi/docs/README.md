# Documentation of wolfsgi.wsgi

The [README](../README.md) shows a first application and the path of a request.
These pages take each part in turn: first the concepts, then the API.

1. [Request](request.md): what the client sent, its body, and the parsers.
2. [Response](response.md): answering, refusing, streaming, sending a file.
3. [Middlewares](middlewares.md): the HTTP session, the access control, CORS,
   and the WSGI middlewares.
4. [Nodes](nodes.md): `Application`, `Mapping`, the errors and the events.
5. [Rendering](rendering.md): HTML, JSON, templates, layouts and slots.
6. [Components](components.md): the users, the flash messages, the static files.

The rest is in [the documentation of wolfsgi.core](../../core/docs/README.md):

- [Resolvers](../../core/docs/resolvers.md): finding the view, and the URL of a
  view.
- [Services](../../core/docs/services.md): the container, the closing phases,
  and writing a component.
- [Formats](../../core/docs/formats.md): `@responds`, JSON, CSV, and writing
  a format.

To start, read the request, the response and `RouteResolver` in the resolvers.
The rest can wait until you need it.

## Three things to tell apart

An application can have all of them at once:

| What                                       | Saved by                         | When |
|--------------------------------------------|----------------------------------|------|
| The HTTP session: the data of a visitor    | the `HTTPSession` middleware     | when the view has answered |
| The transaction of the `transaction` module, for the ZODB | a middleware of the application | when the view has answered |
| The SQL session, of `wolfsgi.sql`             | the service, when it is closed   | after all the middlewares |

See [the closing phases](../../core/docs/services.md#the-closing-phases).

## In production

**Set the level of the log.** wolf logs with
[structlog](https://www.structlog.org), that the application configures. If it
doesn't, everything is formatted and printed, down to one `debug` line for each
404: that takes more than half of the time of the answer. Where the application
is made:

```py
import logging
import structlog


structlog.configure(
    wrapper_class=structlog.make_filtering_bound_logger(logging.INFO))
```

The unexpected errors are still logged, as `critical`. The refusals, like a 404
or a 403, are not: the access log of the server has them.

**Choose the number of threads.** With
[granian](https://github.com/emmett-framework/granian):

```
granian --interface wsgi --blocking-threads 12 --access-log hello:app
```

- `--blocking-threads` is how many requests are answered at the same time, in
  each process. The default is 512, for a single process. A request that uses
  the SQL session keeps its connection until its services are closed, and the
  engine of `wolfsgi.sql` has 15 of them at most: beyond, the requests wait for a
  connection, and fail after 30 seconds. Don't go over 15.
- `--workers` starts several processes, each with its own threads and its own
  connections: the database has to accept them all. A ZODB file can only be
  opened by one.
- `--access-log` writes a line for each request. It is off by default.
- This command only imports the module: this is where
  [`on_init`](nodes.md#the-events) has to be sent, if a component needs it.

**List the hosts** that the application answers to, with
[`TrustedHosts`](middlewares.md#trustedhosts).

## About the examples

The examples of a page follow each other, as a single module, and they are
executed by the tests of wolf. `TestApp`, of
[WebTest](https://docs.pylonsproject.org/projects/webtest/), calls an
application without a server.

The [examples](../../examples/README.rst) are complete applications.
