class BaseTrustedHosts:
    """Answer a 400 to the requests sent to an unknown host.

    The client chooses the host, and it ends up in the absolute URLs, like
    those of `request.url_for`. This wraps any application::

        app = TrustedHosts(app, hosts=("example.com", ".example.org"))

    ".example.org" is this domain and its subdomains. The names are in
    lowercase and without a port: any port is accepted. An IPv6 address keeps
    its brackets.

    A request without a `Host` header is checked with the name of the server,
    used for its URLs.

    `X-Forwarded-Host` is not read here. `ProxyMiddleware` can replace the host
    with it, and has to be outside, for this host to be the one checked::

        app = TrustedHosts(app, hosts=("example.com",))
        app = ProxyMiddleware(app, TrustedProxies(x_host=1))
    """

    def __init__(self, app, hosts: tuple[str, ...]) -> None:
        self.app = app
        self.hosts = hosts

    def is_trusted(self, domain: str) -> bool:
        # "example.com." is the absolute name of "example.com".
        domain = domain.lower().removesuffix(".")
        for host in self.hosts:
            if host.startswith("."):
                if f".{domain}".endswith(host):
                    return True
            elif domain == host:
                return True
        return False
