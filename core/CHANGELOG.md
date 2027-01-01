# Changelog

## 0.1 (unreleased)

The first version. This tells what changed since 2026-12-25, for the
applications made with an earlier version of the `wolf` repository. Those that
run on a WSGI server have to read [that of wolfsgi.wsgi](../wsgi/CHANGELOG.md)
too.

### Breaking changes

**Views**

- `@json` is replaced by `@responds(formats.JSON)`. The formats are in
  `wolfsgi.core.formats`. They write the body: `response_cls.json` is not called
  for the views anymore.

**Modules**

- The `wolf` package doesn't exist anymore. What doesn't depend on the server is
  here:

  | Before | Now |
  |--------|-----|
  | `wolf.app.services.post`, `translation` | `wolfsgi.core.services.post`, `translation` |
  | `wolf.app.container`, `decorators`, `errors`, `events`, `parsers`, `pluggability` | the same names in `wolfsgi.core` |
  | `wolf.abc.resolvers`, `wolf.app.resolvers`, `wolf.resolvers` | `wolfsgi.core.resolvers` |
  | `wolf.abc`, `wolf.pipeline`, `wolf.utils` | the same names in `wolfsgi.core` |

- `wolf.json` is removed. `JSONSchema` is in `authsources.json`.

- In `wolfsgi.core.resolvers`:
  - `RouteResolver` and `Router` in `routing`
  - `TrajectResolver`, `ContextRegistry` and `ViewRegistry` in `traject`
  - `TraversingResolver` and `Publisher` in `traversing`
  - `Params`, `Extra` and `Located` at its root
- `wolf.container` is removed.
- `wolf.abc.identity` is removed, with its `anonymous` user. Without a user,
  `request.get(User, default=None)` returns `None`.
- The names of the loggers are those of the new modules, like
  `wolfsgi.core.application`.

**Services**

- A service that saves the data of the request when it is closed, or that does
  something that can't be undone, has to declare it on its factory, with
  `@closing(Phase.COMMIT)` or `@closing(Phase.AFTER_COMMIT)`. It then receives
  the error of the request, a `HTTPError` included, and can give up. The
  others are closed as if nothing had failed. See
  `wolfsgi.core.container`.
- `add_finisher` is removed from the responses. Use a service closed in
  `Phase.AFTER_COMMIT`.
- `PostOffice` sends the mails after the SQL commit, in `Phase.AFTER_COMMIT`,
  and doesn't send those of a request that failed. A `HTTPError` is a failure:
  return a response to refuse something and still send them.
- `PostOffice` needs the function that creates the messages:
  `PostOffice(path, create_message)`. Use that of
  [postrider](https://pypi.org/project/postrider/),
  `from postrider import create_message`, or yours. `Mailman.post` keeps the same
  arguments, gives them to it, and returns the message, to complete or remove
  it. `Mailman.create_message` is this function, and can't be called on the class
  anymore: the one that `wolfsgi.core` had forgot the `Date` and `Message-ID`
  headers. See [the mails](docs/services.md#mails-postoffice).
- When a service fails while it is closed, like a SQL commit, the client
  receives a 500. The error was only logged.
- The phases don't concern what a middleware saves, before the services are
  closed: the HTTP session, or the transaction of the `transaction` module.

- The container of a request has the `register_local_factory` of svcs: it
  doesn't replace a service that was already given. Use `register_local_value`.
- `SessionAuthenticator.remember` doesn't give the `Source` of the user as a
  service anymore. It was only there during the request of the login.

**Resolvers**

- `register`, in the registries of the contexts and the views, takes `methods`
  before `pipeline`, as `Router` does.
- `ContextRegistry` is a `Trail` of
  [trailway](https://pypi.org/project/trailway/), which is now required. The
  factories are written as before, with these changes:
  - `register` doesn't take `methods` anymore: a factory is used for all of them.
  - `resolve(root, path, request, extra=None, partial=False)` doesn't take the
    HTTP method. `extra` is what the requirements of the factories receive.
  - `ContextNotFound` is replaced by the `NotFound` of trailway.
  - What `reverse` returns starts with a single `/`.
- `Located` comes from trailway. It can still be imported from
  `wolfsgi.core.resolvers`.
- The path of a request is not decoded twice by `TraversingResolver`: `%2541`
  is `%41`, not `A`.
- Two views for the same path and the same method, with the same requirements
  and the same priority, raise a `ValueError`, when they are registered or
  merged. The second one was never used. The same goes for the factories of
  `ContextRegistry`.
- `TypedRouter` is removed: use `ViewRegistry`, which has all its methods.
- The consumers of `ConsumerRegistry` are created without argument, and
  `BaseConsumer` has no `context` anymore: use the `obj` that `resolve`
  receives, which was the same object.
- The `request` is not in `Extra` anymore. The requirements still receive it.
- The resolvers fill `request.params` and `request.extra`. A factory registered
  for `Params` or `Extra` by an application has to put its own dict there: see
  [the resolvers](docs/resolvers.md#params-and-extra).

**Parsers and cookies**

- `BodyParser` raises the `ContentTooLarge` and the `ParsingException` of kettu,
  not a `HTTPError`. The answers are the same 413 and 400, but the handlers that
  an application has for these types are now used, as on an ASGI server. An
  unknown Content-Type and a refused charset are still a `HTTPError`.
- The `content_type` of an uploaded file is a string, not bytes.
- `wolfsgi.core` requires kettu 0.6. A `%` in the value of a cookie is
  written `%25`: if you encoded your values before giving them to
  `response.cookies`, don't anymore.

### New features

- `@responds` writes what a view returns in a format: JSON, CSV, a body that is
  already written, or a format of the application. See
  [the formats](docs/formats.md).
- `When`, of [prejudice](https://pypi.org/project/prejudice/) 0.3, is a
  requirement made of functions that receive the request. It is a condition for
  the slots and the actions too. Its `error`, a `HTTPConstraintError`, is the
  answer when no view of the path matches. See
  [the requirements](docs/resolvers.md#with-simple-functions).
- `responds` is a class: `responds.find(view)` gives the one of a view, with its
  format and its status, and `responds.raw(view, request)` calls this view without
  making a response. See [the formats](docs/formats.md#api).
- `request.params` and `request.extra`: the dicts that `request.get(Params)`,
  `request.get(Extra)` and `@ondemand` give. They are not services created at
  each request anymore, unless something asks for them. An error handler can
  read them too, once the services are closed.
- `request.url_for` returns the URL of a view, with any resolver.
- `TraversingResolver.path_for` is available.
- `TrajectResolver.path_for` accepts the `parent` of the target.
- `TrajectResolver.path_for` finds the URLs through the factories that are
  registered for a parent of a class, as the requests do. If one of them is a
  shorter way to the target than those used until now, the URL changes. It also
  accepts the factories that announce a union, or a parent of the target.
- `ContextRegistry.find_step` finds the next factory of a path without calling
  it. `wolfsgi.asgi.traject` uses it, to await the factories.
- The factories of `ContextRegistry` use their `requirements`, as the views do.
  A factory that had some was never used. See
  [the factories](docs/resolvers.md#the-factories).
- The factories of `ContextRegistry` can have their annotations as text, with
  `from __future__ import annotations`: no URL was found through them. A name
  that is only imported under `TYPE_CHECKING` is now a `NameError`, when the
  factory is registered.
- A form with files whose boundary is between quotes, like
  `boundary="----=_Part_1"`, is read. It was a 400 for these clients, often
  written in Java.
- The `HTTPConstraintError` of [prejudice](https://pypi.org/project/prejudice/)
  is answered with its status, its message and its headers, as a `HTTPError` is.
  It was a 500. `app.errors.register(401)` is for both. The `ConstraintError`
  without a status and the `ConstraintsErrors` are still unexpected. See
  [the constraints](../wsgi/docs/nodes.md#the-constraints-of-a-view).
