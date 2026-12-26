"""Shared contract and a polite HTTP client for source connectors."""

import asyncio
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "Mozilla/5.0 (compatible; document reader)"
REQUEST_INTERVAL_SECONDS = 1.0
MAX_REDIRECTS = 3


class SourceUnavailable(Exception):
    """The source refused, failed, or changed shape. The message is safe to show."""


class SourceGone(SourceUnavailable):
    """The address no longer leads to a document."""


@dataclass(frozen=True)
class SourceItem:
    url: str
    title: str
    doc_type: str
    published_on: date | None = None
    # Suggestions for an administrator to confirm, never treated as facts.
    department_code: str | None = None
    regulation_year: str | None = None
    category: str = "other"
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Fetched:
    content: bytes | None  # None when the source reports no change.
    etag: str | None = None
    last_modified: str | None = None


class PoliteClient:
    """Reads one HTTPS host: obeys robots.txt, paces requests, and caps sizes."""

    def __init__(
        self,
        host: str,
        *,
        max_bytes: int,
        transport: httpx.AsyncBaseTransport | None = None,
        interval: float = REQUEST_INTERVAL_SECONDS,
    ) -> None:
        self.base = f"https://{host}/"
        self.host = host
        self.max_bytes = max_bytes
        self.interval = interval
        self._robots: RobotFileParser | None = None
        self._read: dict[str, Fetched] = {}
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(60, connect=15),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=False,
            transport=transport,
        )

    async def __aenter__(self) -> "PoliteClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._http.aclose()

    def resolve(self, href: str) -> str | None:
        """Absolute HTTPS URL on this host, or None for anything else."""
        try:
            parts = urlsplit(urljoin(self.base, href.strip()))
            if (
                parts.scheme not in {"http", "https"}
                or parts.hostname != self.host
                or parts.port not in {None, 80, 443}
            ):
                return None
        except ValueError:
            return None
        return parts._replace(scheme="https", netloc=self.host, fragment="").geturl()

    async def _get(self, url: str, headers: dict[str, str], method: str = "GET") -> tuple[httpx.Response, bytes]:
        for _ in range(MAX_REDIRECTS + 1):
            await asyncio.sleep(self.interval)
            async with self._http.stream(method, url, headers=headers) as response:
                if response.has_redirect_location:
                    target = self.resolve(urljoin(url, response.headers.get("location", "")))
                    if target is None:
                        raise SourceUnavailable("The source redirected to another site, usually a sign-in page")
                    url = target
                    continue
                body = bytearray()
                async for block in response.aiter_bytes():
                    body.extend(block)
                    if len(body) > self.max_bytes:
                        raise SourceUnavailable("The file is larger than the upload limit")
                return response, bytes(body)
        raise SourceUnavailable("The source redirected too many times")

    async def _allowed(self, url: str) -> bool:
        if self._robots is None:
            robots = RobotFileParser()
            response, body = await self._get(urljoin(self.base, "robots.txt"), {})
            if response.status_code >= 500 or response.status_code in {401, 403, 429}:
                raise SourceUnavailable("The source's crawling rules could not be read")
            robots.parse(body.decode("utf-8", "replace").splitlines() if response.status_code == 200 else [])
            self._robots = robots
        return self._robots.can_fetch(USER_AGENT, url)

    async def fetch(self, url: str, *, etag: str | None = None, last_modified: str | None = None) -> Fetched:
        target = self.resolve(url)
        if target is None:
            raise SourceUnavailable("The address is outside the approved source")
        if target in self._read:
            return self._read[target]
        conditions = {"If-None-Match": etag, "If-Modified-Since": last_modified}
        try:
            if not await self._allowed(target):
                raise SourceUnavailable("The source's robots.txt does not allow this page")
            response, body = await self._get(target, {name: value for name, value in conditions.items() if value})
        except httpx.HTTPError as exc:
            raise SourceUnavailable("The source could not be reached") from exc
        if response.status_code == 304:
            return Fetched(None, etag, last_modified)
        if response.status_code in {401, 403}:
            raise SourceUnavailable("The source requires a sign-in for this page")
        if response.status_code in {404, 410}:
            raise SourceGone("The site no longer has this page")
        if response.status_code != 200:
            raise SourceUnavailable(f"The source answered with status {response.status_code}")
        return Fetched(body, response.headers.get("etag"), response.headers.get("last-modified"))

    async def exists(self, url: str) -> bool:
        """Whether the source serves this file, without downloading it."""
        target = self.resolve(url)
        if target is None or not await self._allowed(target):
            return False
        try:
            response = (await self._get(target, {}, "HEAD"))[0]
            # Some servers answer a missing file with a web page and status 200.
            return response.status_code == 200 and not response.headers.get("content-type", "").startswith("text/html")
        except httpx.HTTPError as exc:
            raise SourceUnavailable("The source could not be reached") from exc

    async def page(self, path: str) -> str:
        """A page read while looking for links is kept, so it isn't asked for twice in one check."""
        fetched = await self.fetch(path)
        if target := self.resolve(path):
            self._read[target] = fetched
        return (fetched.content or b"").decode("utf-8", "replace")
