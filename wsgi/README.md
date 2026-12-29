# wolfsgi.wsgi

The applications of [wolf](../README.md) on a WSGI server: sites and APIs, with
the templates, the resources of the pages, the flash messages and the static
files.

wolf is not released yet. It needs Python 3.13 or later, and is installed from
its repository:

```
pip install \
  "wolfsgi.core@git+https://github.com/WolfSGI/wolfsgi.git#subdirectory=core" \
  "wolfsgi.wsgi@git+https://github.com/WolfSGI/wolfsgi.git#subdirectory=wsgi"
```

## A first application

```python
from html import escape
from wolfsgi.wsgi import Application, Response


app = Application()


@app.resolver.router.register("/hello/{name}")
def hello(request):
    name = escape(request.route.params["name"])
    return Response.html(f"Hello {name}")
```

`app` is a WSGI application, for any WSGI server: wolf doesn't install one. Here
is an example with [granian](https://github.com/emmett-framework/granian), if
this file is `hello.py`:

```
pip install granian
granian --interface wsgi --blocking-threads 4 hello:app
```

`--blocking-threads` is how many requests are answered at the same time. By
default, there can be hundreds of them: with a database, stay below the number
of its connections.

Then open <http://localhost:8000/hello/you>.

While you develop, a server can often restart the application each time that a
file changes. This is an option of the server, not of wolf. The one of granian
watches the current folder, and needs an extra:

```
pip install "granian[reload]"
granian --interface wsgi --blocking-threads 4 --reload hello:app
```

The files that the application writes there restart it too. Leave out their
folder, such as `--reload-ignore-dirs mails`.

In production, list the hosts it answers to. The client chooses the host, and
the absolute URLs are made with it. Any other host gets a 400:

```python
from wolfsgi.wsgi.hosts import TrustedHosts


wsgi_app = TrustedHosts(app, hosts=("example.com", ".example.org"))
```

`.example.org` is this domain and its subdomains. Give `wsgi_app` to the server,
instead of `app`.

The log and the threads have to be set too: see
[In production](docs/README.md#in-production).

## The path of a request

1. The *sinks* come first: other WSGI applications, each under its own path,
   like the static files. If one of them matches, it answers alone.
2. The `Request` is created, then bound to its services. `request.get` gives
   them, by class. A service is created when it is first asked for.
3. The middlewares are called, the first of the list first: `HTTPSession`,
   `NoAnonymous`, `CORS`, or yours.
4. The resolver finds the view and calls it.
5. The view returns a `Response`, or raises a `HTTPError` to refuse. With
   `@responds` and a format, such as `formats.HTML` or `formats.JSON`, it can
   return a string or a dict instead. `@renderer` fills a template first. See
   [Rendering](docs/rendering.md).
6. The middlewares receive the response, in the reverse order. `HTTPSession`
   saves the HTTP session here.
7. The services are closed. `wolfsgi.sql` commits its SQL session here, unless
   the request has failed.
8. The response is sent.

Any unexpected error, from the second step to the seventh, becomes a 500. The
application can have [its own answers](#answering-to-the-errors) to the errors:
they are given after the seventh step, once the services are closed. What is
saved, when, and what a failure cancels are described in
[`wolfsgi.core.container`](../core/src/wolfsgi/core/container.py).

## Answering to the errors

The errors are described in plain text, unless the application has its own
answer, for a status, for a family of them like `"4**"`, or for a type of error:

```python
class OutOfStock(Exception):
    pass


@app.errors.register(404)
def not_found(request, error):
    return Response.html("<h1>There is nothing here.</h1>", status=404)


@app.errors.register(OutOfStock)
def out_of_stock(request, error):
    return Response.error(409, f"There is no {error} left.")


@app.resolver.router.register("/buy/{name}")
def buy(request):
    raise OutOfStock(request.route.params["name"])
```

A view, or a function that it calls, only has to raise the error. See
[the errors](docs/nodes.md#the-errors) for a page with the layout, and for the
unexpected ones.

## Services

A component is installed with `app.use`, and registers the services it gives:

```python
from pathlib import Path
from postrider import create_message
from wolfsgi.core.services.post import Mailman, PostOffice


app.use(PostOffice(Path("mails"), create_message))


@app.resolver.router.register("/contact", methods=["POST"])
def contact(request):
    request.get(Mailman).post(
        "me@example.com", ["you@example.com"], "Hello", "A text.")
    return Response.redirect(request.application_uri)
```

The mails are put in the `mails` folder, a `Maildir`: another program sends
them. Here it is [postrider](https://pypi.org/project/postrider/), whose
`create_message` makes them too. You can give your own function.

## Choosing a resolver

| Resolver             | Module                            | How it finds the view |
|----------------------|-----------------------------------|-----------------------|
| `RouteResolver`      | `wolfsgi.core.resolvers.routing`   | by the path alone |
| `TrajectResolver`    | `wolfsgi.core.resolvers.traject`   | the path gives an object, made by a factory, then a view for its class |
| `TraversingResolver` | `wolfsgi.core.resolvers.traversing`| the path is followed from object to object, like folders, then a view for the class of the last one |

Start with `RouteResolver`: an application has one by default. `TrajectResolver`
suits the objects of a SQL database, and `TraversingResolver` a tree of objects,
like the ZODB. Give them to the application:
`Application(resolver=TrajectResolver())`. See
[the resolvers](../core/docs/resolvers.md).

## Going further

- [The documentation](docs/README.md): the concepts and the API, part by part.
- [The examples](../examples/README.rst): complete applications, with each of
  the resolvers.
