# wolf

A web framework: routing, services, middlewares and rendering, that you
assemble explicitly. This repository has several packages:

| Package | |
|---------|---|
| [`wolfsgi.wsgi`](wsgi/README.md) | sites and APIs, on a WSGI server. **Start here** |
| [`wolfsgi.asgi`](asgi/README.md) | APIs on an ASGI server: async views and WebSockets, no page |
| [`wolfsgi.core`](core/README.md) | what they share: the resolvers, the services, the errors. It is installed with them |
| [`wolfsgi.sql`](sql/README.md) | a SQL session for each request, with SQLModel, sync or async |
| [`wolfsgi.form`](form/README.md) | forms, with deform |
| [`wolfsgi.jwt`](jwt/README.md) | signed tokens |
| [`wolfsgi.openapi`](openapi/README.md) | the types of an API, with pydantic: validation, and a description in OpenAPI |

Each one has its own documentation and its own changelog. The
[examples](examples/README.rst) are complete applications.

wolf is not released yet, and needs Python 3.13 or later. If you come from an
earlier version, read the changelogs of [wolfsgi.wsgi](wsgi/CHANGELOG.md) and
[wolfsgi.core](core/CHANGELOG.md).

## What makes it different

**You choose how a path becomes a view.** wolf has three resolvers: by the path
alone, by factories that make an object from the path, or from object to object
in a tree. They share the same vocabulary: views are registered, merged,
filtered and linked to in the same way. See
[the resolvers](core/docs/resolvers.md), or write yours: it is a class with
a `resolve` method.

**The path is not the only thing that chooses a view.** Several views can share
a URL, each with its *requirements*: on the request, such as the format that the
client prefers, or on the object that was found, such as an invoice that is
already paid. No view starts with a list of `if`. See
[the requirements](core/docs/resolvers.md#requirements).

**When the path is followed from object to object, each class has its own
rules.** A *consumer* tells how to go from an object to the next one. It is
registered for a class, outside of it: your models know nothing about URLs. It
can take several names of the path at once, and several consumers can complete
each other on the same class.

This idea comes from Dawnlight, by Martijn Faassen, and from Cromlech, the
framework that used it.

## Working on wolf

Everything is installed from this folder, then tested package by package:

```
pip install -r requirements.txt
cd wsgi && pytest
```
