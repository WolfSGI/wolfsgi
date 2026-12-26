from pathlib import PurePosixPath


def is_under(path: str, urls: frozenset[PurePosixPath]) -> bool:
    """Whether a path is one of the URLs, or is below one of them."""
    path = PurePosixPath(path)
    return not urls.isdisjoint((path, *path.parents))
