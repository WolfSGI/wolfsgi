# Changelog

## 0.1 (unreleased)

The first version, for those who used `wolf_sql`.

### Breaking changes

- `wolf_sql` becomes `wolfsgi.sql`: `from wolfsgi.sql import Session, SQLDatabase`.
- The SQL session is committed in `Phase.COMMIT`, unless the request has failed.
- It is closed for good at the end of the request: a stream that still uses it
  gets an error.

### New features

- `wolfsgi.sql.asyncio`, for the async views of `wolfsgi.asgi`, with the
  `asyncio` extra.
- After a failure, `SQLDatabase.initialize` can be called again.
- With SQLite, what a refused SQL commit left is cancelled ("database is locked"
  for instance). The next request could commit it.
