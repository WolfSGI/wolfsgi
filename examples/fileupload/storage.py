import tempfile
from typing import BinaryIO, Iterator
from contextlib import contextmanager
from pathlib import Path
from ticketed_filestore.meta import Storage
from wolfsgi.core.pluggability import Installable


class Uploader(dict[str, dict]):

    def __init__(self, path: Path, storage: Storage):
        self._path = path
        self.storage = storage
        super().__init__()

    def upload(self, binary: BinaryIO, metadata: dict) -> str:
        uid = self.storage.new_ticket()
        path = self._path / uid
        self[uid] = metadata
        with path.open('wb+') as target:
            for block in iter(lambda: binary.read(4096), b""):
                target.write(block)
        return uid

    def persist(self):
        for uid, metadata in self.items():
            path = self._path / uid
            with path.open('rb') as target:
                self.storage.store(target, uid, metadata)


class StorageService(Installable):

    def __init__(self, storage: Storage):
        self.storage = storage

    def install(self, application):
        application.services.register_value(Storage, self.storage)
        # svcs hides the errors from the services by default: without the
        # flag, the files would be stored even though the request failed.
        application.services.register_factory(
            Uploader, self.uploader, suppress_context_exit=False)

    @contextmanager
    def uploader(self) -> Iterator[Uploader]:
        with tempfile.TemporaryDirectory() as tmpdirname:
            uploader = Uploader(Path(tmpdirname), self.storage)
            try:
                yield uploader
            except Exception:
                # maybe log.
                raise
            else:
                uploader.persist()
            finally:
                uploader.clear()
