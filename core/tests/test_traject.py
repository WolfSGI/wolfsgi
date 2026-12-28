from wolfsgi.core.resolvers.traject import ContextRegistry


class Root: ...
class Folder: ...


def test_reverse_with_a_pipeline():
    """The annotation is the one of the wrapped factory."""
    def wrapper(factory):
        return lambda *args, **variables: factory(*args, **variables)

    def get_folder(request, parent, *, uid) -> Folder: ...

    contexts = ContextRegistry()
    contexts.register(Root, "/wrapped/{uid}", pipeline=[wrapper])(get_folder)
    assert contexts.reverse(Folder, Root) == "/wrapped/{uid}"
