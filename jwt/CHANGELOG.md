# Changelog

## 0.1 (unreleased)

The first version, for those who used `wolf_jwt`.

### Breaking changes

- `wolf_jwt` becomes `wolfsgi.jwt`: `from wolfsgi.jwt import JWTManager, JWTService`.

### Fixes

- A refused token raises `InvalidSignature`, `ExpiredToken` or `InvalidToken`. It
  was a `NameError`.
