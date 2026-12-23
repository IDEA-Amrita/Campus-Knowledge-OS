"""Local or private Supabase Storage for original document files."""
import asyncio
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import quote

import httpx

from app.core.config import Settings, get_settings


_CONTENT_CHUNK_BYTES = 1024 * 1024
_SAFE_STORAGE_KEY = re.compile(r"^[0-9a-f]{64}$")


class DocumentStorage:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.remote = self.settings.document_storage_backend == "supabase"

    @property
    def staging_directory(self) -> Path | None:
        if not self.remote:
            return Path(self.settings.storage_dir).resolve()
        return None

    def _local_path(self, key: str) -> Path:
        self._validate_key(key)
        return Path(self.settings.storage_dir).resolve() / key

    @staticmethod
    def _validate_key(key: str) -> None:
        if not _SAFE_STORAGE_KEY.fullmatch(key):
            raise ValueError("Document storage key must be a SHA-256 hex digest")

    def _object_url(self, key: str) -> str:
        self._validate_key(key)
        bucket = quote(self.settings.supabase_storage_bucket, safe="")
        object_key = quote(key, safe="")
        return f"{self.settings.supabase_url.rstrip('/')}/storage/v1/object/{bucket}/{object_key}"

    def _headers(self, content_type: str | None = None) -> dict[str, str]:
        api_key = self.settings.supabase_service_role_key
        headers = {"apikey": api_key, "Authorization": f"Bearer {api_key}"}
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    async def store_staged_file(self, staged_path: Path, key: str, content_type: str) -> bool:
        """Persist a staged upload and report whether this call created the object."""
        self._validate_key(key)
        if not self.remote:
            target = self._local_path(key)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                return False
            os.link(staged_path, target)
            return True
        await asyncio.to_thread(self._upload_supabase, staged_path, key, content_type)
        return True

    def _upload_supabase(self, staged_path: Path, key: str, content_type: str) -> None:
        headers = self._headers(content_type)
        headers["x-upsert"] = "true"
        headers["Content-Length"] = str(staged_path.stat().st_size)

        def chunks(file_handle):
            while block := file_handle.read(_CONTENT_CHUNK_BYTES):
                yield block

        with staged_path.open("rb") as source, httpx.Client(timeout=httpx.Timeout(90.0, connect=10.0)) as client:
            response = client.put(self._object_url(key), headers=headers, content=chunks(source))
            response.raise_for_status()

    async def download_to_temp(self, key: str, filename: str) -> tuple[Path, bool]:
        """Return a readable file path and whether the caller must remove it."""
        self._validate_key(key)
        if not self.remote:
            path = self._local_path(key)
            if not path.is_file():
                raise FileNotFoundError(f"Stored document is missing: {key}")
            return path, False
        suffix = Path(filename).suffix[:20]
        return await asyncio.to_thread(self._download_supabase, key, suffix)

    def _download_supabase(self, key: str, suffix: str) -> tuple[Path, bool]:
        descriptor, temporary_name = tempfile.mkstemp(prefix="campus-document-", suffix=suffix)
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as destination, httpx.Client(timeout=httpx.Timeout(90.0, connect=10.0)) as client:
                with client.stream("GET", self._object_url(key), headers=self._headers()) as response:
                    response.raise_for_status()
                    for block in response.iter_bytes(_CONTENT_CHUNK_BYTES):
                        destination.write(block)
            return temporary_path, True
        except Exception:
            temporary_path.unlink(missing_ok=True)
            raise

    async def delete_file(self, key: str) -> None:
        self._validate_key(key)
        if not self.remote:
            self._local_path(key).unlink(missing_ok=True)
            return
        await asyncio.to_thread(self._delete_supabase, key)

    def _delete_supabase(self, key: str) -> None:
        with httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
            response = client.delete(self._object_url(key), headers=self._headers())
            # Cleanup requests are retried after ambiguous network failures;
            # deleting an object that is already gone is a successful outcome.
            if response.status_code == 404:
                return
            response.raise_for_status()
