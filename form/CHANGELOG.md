# Changelog

## 0.1 (unreleased)

The first version, for those who used `wolf_form`.

### Breaking changes

- `wolf_form` becomes `wolfsgi.form`: `from wolfsgi.form import Form, trigger`.
- A POST without form data, or without a known button, is a 400.

### New features

- Several forms can be in the same page, with a `ComposedPage`: see
  [`wolfsgi.composed`](../composed/README.md). One can also be in a slot,
  and display its errors there, with `show_form`: see
  [the documentation](README.md#a-form-in-a-slot).
- `Wizard`: a form in several steps, with a validation of all of them at the end. See
  [the documentation](README.md#a-form-in-several-steps).
- A `trigger` has a `css`, and `conditions`: if one refuses, there is no button, and its
  action is a 400. See [the documentation](README.md#the-buttons).
- `render_form` displays the form, at first or with its errors: replace it to put the form
  in a template. See [the documentation](README.md#a-form-inside-a-page).
- `get_appstruct` gives the first values as they are, even incomplete.
- `TOTPCSRF` protects the forms with a CSRF token, tied to the HTTP session. It is
  checked before any action.
