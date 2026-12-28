"""Read an explicitly configured public UptimeRobot page. Never forward raw records."""

import asyncio
import json
from dataclasses import dataclass
from time import time

from ._cache import AsyncCache
from .base import Client
from .http import UpstreamError

FRESH_SECONDS = 60
STATES = {"success": "正常", "danger": "异常", "warning": "暂停", "paused": "暂停"}


@dataclass(frozen=True)
class Monitor:
    label: str
    status: str
    ratios: tuple[float | None, ...]


@dataclass(frozen=True)
class StatusPage:
    fetched_at: float
    monitors: tuple[Monitor, ...]


class ExpiredStatus(UpstreamError):
    """The cached result expired, and the latest request did not succeed."""


def _ratio(item):
    if not isinstance(item, dict) or item.get("label") == "black":
        return None
    value = item.get("ratio")
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        value = float(value)
    except (ValueError, OverflowError):
        return None
    return value if 0 <= value <= 100 else None


def _monitors(data, labels):
    try:
        items = json.loads(data)["psp"]["monitors"]
    except (ValueError, TypeError, KeyError, RecursionError):
        raise UpstreamError("Invalid public status page") from None
    if not isinstance(items, list) or len(items) > 100:
        raise UpstreamError("Invalid public monitor collection")
    monitors = []
    for index, item in enumerate(items, 1):
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise UpstreamError("Invalid public monitor")
        # Public pages may still put hostnames, paths or personal data in names.
        # Only locally chosen labels (or neutral numbering) leave this client.
        if labels and item["name"] not in labels:
            continue
        label = labels.get(item["name"], f"服务 {index}")
        status = item.get("statusClass")
        ratios = item.get("dailyRatios", [])
        monitors.append(
            Monitor(
                label,
                STATES.get(status, "未知") if isinstance(status, str) else "未知",
                tuple(_ratio(day) for day in ratios[-30:]) if isinstance(ratios, list) else (),
            )
        )
    return tuple(monitors)


class UptimeClient(Client):
    dependencies = ("clients.http",)

    @classmethod
    def build(cls, container):
        return cls(container.clients.http, container.settings)

    def __init__(self, http, settings, clock=time):
        self.http, self.clock = http, clock
        self.page_id = settings.obot_uptime_page_id
        self.labels = settings.obot_uptime_labels
        self.cache = AsyncCache(ttl=FRESH_SECONDS, capacity=1, timeout=8)
        self.last_success = None

    async def close(self):
        await self.cache.close()

    async def _fetch(self):
        data = await self.http.download(
            f"https://stats.uptimerobot.com/api/getMonitorList/{self.page_id}", limit=1024 * 1024
        )
        monitors = await asyncio.to_thread(_monitors, data, self.labels)
        self.last_success = self.clock()
        return StatusPage(self.last_success, monitors)

    def fresh(self, page):
        return 0 <= self.clock() - page.fetched_at < FRESH_SECONDS

    async def current(self):
        if not self.page_id:
            return None
        try:
            return await self.cache.get("public", self._fetch)
        except UpstreamError:
            if self.last_success is not None:
                raise ExpiredStatus("Public monitor data expired") from None
            raise
