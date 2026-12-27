# Changelog

## 0.1 (unreleased)

The first version: the applications of wolf on an ASGI server, for APIs. See
[the README](README.md).

It includes the server-sent events, with `EventStream` and `sse` in
`wolfsgi.asgi.events`.

`HTTPSession` uses the `AsyncSession` of `http_session` 0.7: when a client leaves
while a renewed HTTP session is saved, the previous one is deleted anyway.
