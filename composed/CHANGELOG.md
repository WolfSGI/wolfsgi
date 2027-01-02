# Changelog

## 0.1 (unreleased)

The first version.

### New features

- `ComposedPage` is a page made of other views: one at a time, or all of them. A
  view that is not opened and refuses the request, with a `HTTPError` or a
  `HTTPConstraintError`, is only a link: no failure is logged. See
  [the documentation](README.md).
