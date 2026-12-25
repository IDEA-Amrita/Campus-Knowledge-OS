"""Where original files are kept. Only this class touches paths, so another store can replace it."""

import asyncio
from abc import ABC, abstractmethod
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings


class StorageBackend(ABC):
    @abstractmethod
    async def save(self, key: str, content: bytes) -> None: ...

    @abstractmethod
    def path(self, key: str) -> Path: ...


class LocalStorageBackend(StorageBackend):
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("The key points outside the storage folder")
        return path

    async def save(self, key: str, content: bytes) -> None:
        await asyncio.to_thread(self._write, self.path(key), content)

    @staticmethod
    def _write(path: Path, content: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".partial")
        partial.write_bytes(content)
        partial.replace(path)


@lru_cache
def get_storage() -> StorageBackend:
    return LocalStorageBackend(get_settings().storage_root)
