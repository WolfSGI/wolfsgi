Examples for wolf
#################

From this folder, in a clone of the whole repository:

.. code-block:: bash

  python -m venv venv
  source venv/bin/activate
  pip install -r requirements.txt
  python example.py routing


You can now access your application on http://localhost:8000

The name is that of a command: `python example.py --help` lists them.


On a WSGI server
################

They are in `wsgi/`: sites with pages, with views that are plain functions.

============== ================== =============================================
Command        Folder             What it shows
============== ================== =============================================
`routing`      `wsgi/routing`     `RouteResolver`: a site with forms, a SQL
                                  database, users, permissions, translations
`traject`      `wsgi/traject`     `TrajectResolver`: folders and documents of a
                                  SQL database, made from the path by factories;
                                  permissions
`zodb`         `wsgi/zodb`        `TraversingResolver`: a tree of objects in a
                                  ZODB, with a transaction for each request
`zodb_async`   `wsgi/zodb_async`  the ZODB connection, opened when a view asks
                                  for it: not during the slow work done before.
                                  Its view is synchronous, despite its name
`graphql`      `wsgi/gql`         GraphQL with strawberry: see `/authors` and
                                  `/documents`
`upload`       `wsgi/fileupload`  files sent in parts, stored, then downloaded
`jobs`         `wsgi/jobs`        a queue and a worker, with Redis: see
                                  `wsgi/jobs/README.rst`
`websockets`   `wsgi/ws`          a WebSocket server in a thread, beside the
                                  application
`all`                             most of them together, each under its own path
============== ================== =============================================

`routing` and `traject` show how to give permissions to the users: the same rule
protects a view and hides its link. See `permissions.py`, which they share. In
`traject`, log in as `ana` to edit the documents of the first type, or as `bob`
for those of the second one: their password is their name.


On an ASGI server
#################

They are in `asgi/`: APIs, with `async def` views and no page.

============== ================== =============================================
Command        Folder             What it shows
============== ================== =============================================
`api`          `asgi/api`         async and sync views, users, a SQL database, a
                                  WebSocket, events sent by the server
`openapi`      `asgi/openapi`     an API that validates what it receives and
                                  describes itself, with `wolfsgi.openapi`: see
                                  http://localhost:8000/docs
============== ================== =============================================


Tests
#####

Each example has its own tests, which also start it as `example.py` does. They
work on a copy: your databases and sessions are not altered.

.. code-block:: bash

  pip install -r requirements-test.txt
  pytest tests                  # every example
  pytest tests/test_routing.py  # a single one

Redis is not needed: the tests of `jobs` replace it with `fakeredis`.

A last test uses a real Redis and a real worker, as the CI does. It is skipped
unless you give it a Redis. The worker executes everything it finds in the
`default` queue: use an empty Redis.

.. code-block:: bash

  docker run --rm -p 127.0.0.1:6379:6379 redis
  TEST_REDIS_URL=redis://localhost:6379 pytest tests/test_jobs.py
