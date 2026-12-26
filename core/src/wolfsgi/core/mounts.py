from collections import UserDict
from pathlib import PurePosixPath


class BaseMapping[App](UserDict[str, App]):
    """Some applications by path.

    "admin", "/admin" and "/admin/" are the same.
    """

    @staticmethod
    def normalize(path: str | PurePosixPath) -> str:
        return str("/" / PurePosixPath(path))

    def __setitem__(self, path: str, script: App):
        super().__setitem__(self.normalize(path), script)

    def __getitem__(self, path: str) -> App:
        return super().__getitem__(self.normalize(path))

    def __delitem__(self, path: str):
        super().__delitem__(self.normalize(path))

    def __contains__(self, path: str) -> bool:
        return super().__contains__(self.normalize(path))
