# Changelog

## 0.1 (unreleased)

The first version: the applications of wolf on an ASGI server, for APIs. See
[the README](README.md).

It includes the server-sent events, with `EventStream` and `sse` in
`wolfsgi.asgi.events`.

`HTTPSession` uses the `AsyncSession` of `http_session` 0.7: when a client leaves
while a renewed HTTP session is saved, the previous one is deleted anyway.

`Mapping` and the sinks find the application of `//admin/x` and `/./admin/x`
under `/admin`. They used to give them to the application under `/`, or to the
one that has the sinks, that saw `/admin/x`.

`FileWrapperResponse` reads the file by its `block_size`, and a parser that an
application registers for `multipart/form-data` is used. Both were ignored.

`ProxyMiddleware` takes a `TrustedProxies` of `kettu.proxy`, instead of numbers:
`ProxyMiddleware(app, TrustedProxies(x_for=2))`. This needs kettu 0.7.
`X-Forwarded-Host`, `X-Forwarded-Port` and `X-Forwarded-Prefix` are now ignored
by default, without any warning: `TrustedProxies(x_host=1, x_port=1, x_prefix=1)`
does as before. See [that of wolfsgi.wsgi](../wsgi/CHANGELOG.md).
