# Changelog

## 0.1 (unreleased)

The first version, for those who used `wolf_form`.

### Breaking changes

- `wolf_form` becomes `wolfsgi.form`: `from wolfsgi.form import Form, trigger`.
- A POST without form data, or without a known button, is a 400.

### New features

- Several forms can be in the same page, with a `ComposedPage`: see
  [the rendering](../wsgi/docs/rendering.md#pages-made-of-other-views).
- `TOTPCSRF` protects the forms with a CSRF token, tied to the HTTP session. It is
  checked before any action.
