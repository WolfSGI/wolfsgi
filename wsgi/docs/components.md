# Components

What `wolfsgi.wsgi` gives to install with `app.use`, next to
[those of `wolfsgi.core`](../../core/docs/services.md#the-components-of-wolfsgicore):
the mails and the translations. How to write one is
[explained there](../../core/docs/services.md#components). The
[`UI`](rendering.md#ui) of the pages is a component too.

```python
from pathlib import Path
from webtest import TestApp
from wolfsgi.wsgi import Application, Response


app = Application()
client = TestApp(app)
```

## Flash messages: `Flash`

`Flash(key="flashmessages")` gives a `SessionMessages`: some messages to show on
the next page. They are kept in the HTTP session, under this key, so
[`HTTPSession`](middlewares.md#httpsession) is needed.

```py
from wolfsgi.wsgi.services.flash import Flash, SessionMessages


app.use(Flash())


def save(request):
    request.get(SessionMessages).add("Saved.", type="success")
    return Response.redirect(request.application_uri)


def show(request):
    for message in request.get(SessionMessages):
        ...  # message.body and message.type
```

- `add(body, type="info")` adds a message.
- Iterating gives each `Message(body, type)` and removes it: a message is shown
  once.

## Users: `SessionAuthenticator`

It gives two services:

- `authsources.identity.User`: the current user, or `None`. This is what the
  [access control](middlewares.md#noanonymous-and-protected) reads. If no
  authenticator is installed, `request.get(User, default=None)` is also `None`;
- `authsources.authenticator.Authenticator`: to log in and out.

The users come from *sources*, of the
[authsources](https://pypi.org/project/authsources/) package: a dict, a
database, a LDAP directory... The id of the user is kept in the HTTP session,
with the name of the source.

A whole example, with a login page, is in
[the middlewares](middlewares.md#a-login-page).

- `SessionAuthenticator(*, user_key, sources=None)`: `user_key` is the name used
  in the HTTP session, and `sources` a dict of sources by name.
- `challenge(request, credentials)`: ask each source that can do it whether it
  knows these credentials. Returns the name of the source and the user, or
  `(None, None)`. This doesn't log in.
- `remember(request, source_id, user)`: log in. The user is known immediately,
  and the id of the HTTP session changes.
- `forget(request)`: log out. The HTTP session is emptied, and its id changes.
- `identify(request)`: the current user. `request.get(User)` calls it once.

What a source can do depends on its actions:

| Protocol of `authsources` | Used by     | |
|---------------------------|-------------|---|
| `Preflight`               | `identify`  | recognizes a user from the request alone, like a token or a [`Basic` password](middlewares.md#without-a-login-page-basic) |
| `Getter`                  | `identify`  | finds a user by id |
| `Challenge`               | `challenge` | checks some credentials |

The source is bound to the request: an action finds it in `self.source.bindings["request"]`, and can use its services.

To remember the user elsewhere than in the HTTP session, inherit from
`BaseAuthenticator` and write `get_stored_info`, `remember` and `forget`.

## Static files: `ResourceManager`

It serves the files of a `Repository` of
[html_resources](https://pypi.org/project/html_resources/), under a path:

```python
from html_resources.library import Library
from html_resources.store import Repository
from wolfsgi.wsgi.resources import ResourceManager


static = Path("static").resolve()
static.mkdir()
(static / "style.css").write_text("p { color: teal }")

repository = Repository()
repository.add(Library.from_discovery("shop", static))
app.use(ResourceManager(repository, "/static"))

answer = client.get("/static/shop/style.css")
assert answer.content_type == "text/css"
etag = {"If-None-Match": answer.headers["ETag"]}
client.get("/static/shop/style.css", headers=etag, status=304)

part = {"Range": "bytes=0-0"}
assert client.get("/static/shop/style.css", headers=part, status=206).text == "p"
```

It answers before the middlewares: **these files are public**, even with
`NoAnonymous`. All those of the repository can be downloaded: choose them with
the `restrict` argument of `from_discovery`.

- `ResourceManager(repository, path, *, cache_control="no-cache")`: by default,
  the browser keeps the files but asks each time if they have changed: it then
  receives a 304, without the file. With `cache_control="max-age=3600"`, it
  doesn't ask for an hour, and can show an old version. `If-Match` and
  `If-Unmodified-Since` can give a 412. The ETags are weak: `If-Match` only
  accepts `*`, and a download is resumed with the date.

It also gives a `BoundResources`, with which a view adds its styles and its
scripts to the page: see [the resources of a page](rendering.md#the-resources-of-a-page).

There is **one for an application**: all its libraries go in the same repository. If a
second one is installed, a warning is logged: both serve their files, but the pages only
get the resources of the last one. An application mounted under another one has its own.

**Fill the repository before the first request**: the tags of a page are kept, and a
file that was missing when they were made is not added to this page later.

A file can be modified without a restart, except those bound with `library.bind()`:
their `integrity` is computed once, and a browser refuses a script or a style that
doesn't match it. While you develop, `--reload` of granian (or `GRANIAN_RELOAD=true`)
restarts the application. It needs `granian[reload]`, and watches the current folder:

- for files that are elsewhere, add `--reload-paths`. It replaces the default: give the
  folder of the application too;
- any file written there, like a log, also restarts it: leave it out with
  `--reload-ignore-paths` and its absolute path.
