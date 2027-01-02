from html_resources.needed import NeededResources
from html_resources.resources import InlineResource


class BoundResources(NeededResources):
    """What a page needs, for the current request."""

    def __init__(self, manager, *args, **kwargs):
        # The `ResourceManager`: it knows the URLs.
        self.manager = manager
        super().__init__(*args, **kwargs)

    def apply(self, body: str | bytes, base_uri: str = "") -> bytes:
        if isinstance(body, str):
            body = body.encode()

        if len(self.data) == 0:
            return body

        # Most of the time, a view always needs the same ones.
        get_tags = self.manager.get_tags
        for resource in self.data:
            if isinstance(resource, InlineResource):
                # Its code can be made for this request, with personal data:
                # it is not kept.
                get_tags = self.manager.make_tags
                break

        top, bottom = get_tags(tuple(self.data), base_uri)
        if top:
            body = body.replace(b"</head>", top + b"</head>", 1)
        if bottom:
            # The last one: a script of the page can contain "</body>".
            before, closing, after = body.rpartition(b"</body>")
            if closing:
                body = before + bottom + closing + after
        return body
