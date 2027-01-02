# Changelog

## 0.1 (unreleased)

The first version. This tells what changed since 2026-12-25, for the
applications made with an earlier version of the `wolf` repository. The services,
the resolvers and the parsers are in
[the changelog of wolfsgi.core](../core/CHANGELOG.md).

### Breaking changes

**Views**

- `@html` is replaced by `@responds(formats.HTML)`, and `@html(resources=[...])` by
  `@responds(formats.HTML, resources=[...])`. Both names are in
  `wolfsgi.wsgi.rendering`.

**Modules**

- The `wolf` package doesn't exist anymore. A WSGI application needs
  `wolfsgi.wsgi`, that installs `wolfsgi.core`:

  | Before | Now |
  |--------|-----|
  | `wolf.app`, `wolf.app.request`, `wolf.app.response`, `wolf.app.nodes`: `Application`, `Request`, `Response`, `FileWrapperResponse`, `Mapping`, `Node` | `wolfsgi.wsgi` |
  | `wolf.app.middlewares` | `wolfsgi.wsgi.middlewares` |
  | `wolf.app.render`, `wolf.rendering` | `wolfsgi.wsgi.rendering` |
  | `wolf.app.services.auth`, `flash` | `wolfsgi.wsgi.services.auth`, `flash` |
  | `wolf.app.services.resources` | `wolfsgi.wsgi.resources` |
  | `wolf.wsgi.hosts`, `wolf.wsgi.proxy` | `wolfsgi.wsgi.hosts`, `wolfsgi.wsgi.proxy` |

- `wolfsgi.wsgi.auth` and `wolfsgi.wsgi.flash` are moved to
  `wolfsgi.wsgi.services.auth` and `wolfsgi.wsgi.services.flash`. The former paths
  are not kept.
- The names of the loggers are those of the new modules, like
  `wolfsgi.wsgi.application`. The keys of the environ start with `wolfsgi.`
  too.

**Proxies**

- `ProxyMiddleware` takes a `TrustedProxies` of `kettu.proxy`, instead of
  numbers: `ProxyMiddleware(app, x_for=2)` is replaced by
  `ProxyMiddleware(app, TrustedProxies(x_for=2))`. This needs kettu 0.8.
- **`X-Forwarded-Host`, `X-Forwarded-Port` and `X-Forwarded-Prefix` are ignored
  by default**, without any warning: the URLs change if your proxy sets them.
  Ask for those that it sets:
  `ProxyMiddleware(app, TrustedProxies(x_host=1, x_port=1, x_prefix=1))` does as
  before. A proxy that doesn't set them let those of the client through, that
  could choose the host of the URLs.
- The slash at the end of `X-Forwarded-Prefix` is ignored: with `/app/`, the
  URLs started with `/app//`.
- A malformed `X-Forwarded-Host` is answered with a 400. The `ParsingException`
  was raised to the server. So is a malformed `Host` with a `X-Forwarded-Port`.

**Request**

- `request.context` is renamed `request.services`.
- `with request(registry)` is replaced by `with request.bind(registry)`.
- `request.bind` doesn't register `Request`, `Cookies`, `Query`, `Data` and
  `MatchedRoute` anymore: the application does it when it is created. For a
  registry without an application, as in a test, call
  `register_request_services(registry, Request)`, of `wolfsgi.core.request`.
- Without its services, `request.get` raises a `RuntimeError`, instead of a
  `NotImplementedError`.
- `accept`, `accept_language`, `authorization`, `content_length`, `range` and
  the `if_*` are read from `request.headers`: `request.headers.accept`. The
  `if_*` that are missing are `None`.
- `Request` doesn't accept `response_cls` as an argument anymore: this is an
  attribute of the class. Give your own class to the application, with
  `Application(request_cls=MyRequest)`.

**HTTP session**

- `HTTPSession` has no `save_new_empty` option anymore: a new HTTP session is
  only saved if something is in it.

**Response**

- `Response.to_json(200, data)` is replaced by `Response.json(data)`.
- `Response.html(200, body)` is replaced by `Response.html(body)`.
- In `Response.html`, `Response.json` and `Response.redirect`, `status` and
  `headers` are given by name: `Response.redirect(url, status=302)`. The
  former `code` is named `status`.
- `Response.redirect` doesn't accept a `body` anymore, and needs a location.
- `FileWrapperResponse` is a `Response`. Its file is in `body`, and its
  `block_size` is given by name.
- A response without a body is empty. It used to have the description of its
  status.
- `response.add_finisher` is removed, and nothing replaces it on the response.
  For something to do once the data is saved, use a service closed in
  `Phase.AFTER_COMMIT`: see
  [after the response](docs/response.md#after-the-response).
- A whole body is sent as a list, that granian sends faster. A response can't be
  iterated anymore: what it returns when it is called can. Its `close()` only
  closes the body, and the server calls that of the body itself.

**HTTP sessions and authorization**

- `HTTPSession` saves the HTTP session for any response, a 4xx included. It
  only used to save it below 400. An error still prevents it.
- Without a `TTL`, the cookie of the HTTP session lasts as long as the
  sessions of the store, instead of one hour.
- This cookie is only sent to the host that gave it. Set `domain` to share it
  with the subdomains.
- The id of the HTTP session changes when a user logs in or out.
- `http_session` 0.5 or newer is needed, with the matching version of its stores.
  They write JSON and not `pickle` anymore: empty the store when upgrading, or
  the existing HTTP sessions raise an error.
- `Protected` leaves open the login page, and what is under it.

**Rendering**

- A layout is called with `view` and `context` by name: its parameters must
  have these names. Its template receives those of the page, as the templates
  of the slots do. They don't have to be returned anymore.
- The `resources` of `UI` are given in the order of the page, in a list. A
  `set` raises a `TypeError`.
- A resource whose file is not in the repository of the `ResourceManager` is not added to
  the page anymore, and a warning gives its path. Its tag was added with a URL that
  answered 404. If something else serves it, like the web server, give it a `root`:
  `JSResource("shop/chart.js", root="/assets")`. The path is that of the repository, as
  it is: `/shop/chart.js` and `shop/chart.js?v=2` are not found.
- `BoundResources` is created by `ResourceManager` only: it doesn't accept a path
  anymore.

**Nodes**

- An unexpected error in any node, like a `Mapping`, becomes a 500. It used to
  be raised again, for the server. Override `handle_exception` to return
  `None`, and it still is.
- In a `Mapping`, an application under `/` is found for a path that starts with
  two slashes, like `//page`. It was a 404.
- A `Mapping` normalizes the path as `request.path` does: `//admin/x` is under
  `/admin`. It used to be given to the application under `/`, or to the one that
  has the sinks, that saw `/admin/x`. A path that is not valid UTF-8 is a 400,
  even for an application of another framework.

### New features

- `Application()` has a `RouteResolver` by default, as in `wolfsgi.asgi`. Give
  a `resolver` to choose another one, or to use a router that already exists.
- `embed` and the service `Embedded`, in `wolfsgi.wsgi.rendering.embedded`, tell a
  view where it is in a larger page: its URL, and what makes its ids unique. See
  [the rendering](docs/rendering.md#a-view-in-a-larger-page). The pages made of other
  views are in their own package, [`wolfsgi.composed`](../composed/README.md).
- A view can only live in a slot, like a form, and answer there: `/page/@@slot:name`, or
  `/page/@@slot:manager/item`, is its address. The page is displayed with its `GET`, and
  only this view receives the POST. The slot only has to return `show_view`. See
  [the rendering](docs/rendering.md#a-view-that-only-lives-in-a-slot).
- `HTTPSession` warns when it has no `salt`: the HTTP sessions are lost at
  each restart.
- `app.errors` has the answers of an application to the errors, by type:
  `@app.errors.register(IntegrityError)`, or by status:
  `@app.errors.register(404)`. A handler receives the request and
  the error, once the services are closed. The types are in
  `app.errors.types`, the statuses in `app.errors.statuses`, and
  `404 in app.errors` tells if one is registered. Without any, nothing changes:
  the errors are described in plain text. See
  [the errors](docs/nodes.md#the-errors).
- `Response.error(409, "It already exists.")` describes an error in plain text,
  and `Response.from_httperror(error)` a `HTTPError`. The errors of an
  application are made by its own `response_cls`: override `error` to give them
  another format.
- `ResourceManager` answers 304, without the file, when the browser already has
  it. The browser asks each time, unless another `cache_control` is given:
  `ResourceManager(repository, "/static", cache_control="max-age=3600")`.
- A warning is logged when a second `ResourceManager` is installed: the pages only get
  the resources of the last one. An application needs a single one, with all its
  libraries in the same repository.
- `ui.resource_url(request, "shop/logo.svg")` gives the URL of a file of a library, like
  an image, to a template. See
  [the resources of a page](docs/rendering.md#the-resources-of-a-page).
- The tags of the resources are made once for the same resources and the same host: a
  page that needs some is faster. The repository has to be filled before the first
  request.
- `ResourceManager` answers 412 when the condition of `If-Match` or
  `If-Unmodified-Since` is not met.
- `FileWrapperResponse`, and so `ResourceManager`, sends the part of a file that
  is asked for with `Range`: a download can be resumed, and a browser can move
  in a video. This is for a `Path`. `Accept-Ranges` changes it: `none` always
  sends the whole file, and `bytes` allows it for an open file. See
  [sending a file](docs/response.md#sending-a-file).
- `FileWrapperResponse` accepts any open binary file that has `seek`, and not
  only a `BytesIO`. The response closes it.
- `FileWrapperResponse` reads blocks of 64 KB by default, instead of 4 KB: a
  large file is sent faster. `block_size` changes it.
- `NoAnonymous` and `Protected` have a `challenge`, the `WWW-Authenticate` header
  of their 401: `NoAnonymous(challenge='Basic realm="Heroes"')`. There is none by
  default. See
  [an example with `Basic`](docs/middlewares.md#without-a-login-page-basic).
- A source is bound to the request for its `Preflight` action too, as for the
  others: it is in `self.source.bindings["request"]`.
- `TrustedHosts`, a WSGI middleware in `wolfsgi.wsgi.hosts`, answers 400 to any
  other host: `TrustedHosts(app, hosts=("example.com", ".example.org"))`.
- A static file that changes while the application is running is sent whole:
  its `Content-Length` was the one of the start.
