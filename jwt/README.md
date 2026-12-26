# wolfsgi.jwt

Signed tokens for [wolf](https://github.com/WolfSGI/wolfsgi), with
[PyJWT](https://pyjwt.readthedocs.io/). It has nothing to await: it works with
`wolfsgi.wsgi` and `wolfsgi.asgi`.

```python
from pathlib import Path
from wolfsgi.jwt import JWTManager, JWTService

app.use(JWTService(
    private_key=Path("identities/jwt.priv"),
    public_key=Path("identities/jwt.pub")))


@app.resolver.router.register("/token")
def token(request):
    token = request.get(JWTManager).get_token({"user": "ana"}, delta=60)
    return Response.json({"token": token})
```

The keys are RSA ones, in PEM. `delta` is in minutes. `verify_token(token)`
gives the data back, or raises an `InvalidSignature`, an `ExpiredToken` or an
`InvalidToken`.
