"""Optional, administrator-specified version metadata. Never retrieve packages."""

import json
import re
from urllib.parse import urlsplit

import httpx

from ..board import BoardError
from ._cache import AsyncCache
from .base import Client
from .http import HttpClient, UpstreamError
from .hydro import PublicTransport


class ArcVersionClient(Client):
    @classmethod
    def build(cls, container):
        return cls(container.settings.obot_arc_version_url)

    def __init__(self, url: str | None, *, transport=None):
        self.url = url
        self.http = HttpClient(transport=transport or PublicTransport()) if url else None
        self.cache = AsyncCache[str](ttl=300, capacity=1, timeout=8)

    async def _fetch(self) -> str:
        try:
            parts = urlsplit(self.url)
            if (
                parts.scheme != "https"
                or not parts.hostname
                or parts.port not in {None, 443}
                or parts.username is not None
                or parts.password is not None
                or parts.query
                or parts.fragment
            ):
                raise ValueError
            data = await self.http.download(self.url, limit=16 * 1024)
            response = json.loads(data)
            version = response["value"]["version"]
            if (
                response["success"] is not True
                or not isinstance(version, str)
                or not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,8}){0,3}(?:[-+][A-Za-z0-9_-]{1,12})?", version)
            ):
                raise ValueError
            return version
        except (
            ValueError,
            KeyError,
            TypeError,
            BoardError,
            RecursionError,
            httpx.InvalidURL,
            httpx.HTTPError,
        ):
            raise UpstreamError("Version metadata unavailable") from None

    async def version(self) -> str | None:
        if not self.http:
            return None
        return await self.cache.get("version", self._fetch)

    async def close(self):
        await self.cache.close()
        if self.http:
            await self.http.close()
