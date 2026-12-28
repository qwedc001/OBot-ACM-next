"""Public release information and external monitoring, independent of maintenance."""

from collections import Counter
from dataclasses import asdict
from datetime import datetime
from zoneinfo import ZoneInfo

from .. import __version__
from ..clients.artifacts import ArtifactUnavailable
from ..clients.http import UpstreamError
from ..clients.jobs import QueueClosed, QueueFull
from ..clients.uptime import ExpiredStatus
from ..contracts import Role
from ..messages import Image, Message, Text
from ..responses import text_chunks
from ..views.ops import AboutBackend, UptimeBackend
from .base import Service

EXPIRED = "外部监测数据已过期，请稍后重新查询。"


class InfoService(Service):
    dependencies = ("clients.renderer", "clients.uptime")

    @classmethod
    def build(cls, container):
        return cls(container.catalog, container.clients.renderer, container.clients.uptime)

    def __init__(self, catalog, renderer, uptime):
        self.catalog, self.renderer, self.uptime = catalog, renderer, uptime
        renderer.register("about", AboutBackend())
        renderer.register("uptime", UptimeBackend())

    async def _reply(self, actor, view, model, title, text, images):
        if not images:
            return text_chunks(text)
        try:
            artifacts = await self.renderer.render_pages(actor, view, model)
            messages = []
            for index, artifact in enumerate(artifacts, 1):
                data = await self.renderer.artifacts.read(actor, artifact.id)
                label = f"{title} · {index}/{len(artifacts)}" if len(artifacts) > 1 else title
                messages.append(Message(Text(label), Image(data)))
            return tuple(messages)
        except (ImportError, OSError, ValueError, TimeoutError, QueueClosed, QueueFull, ArtifactUnavailable):
            return text_chunks(text + "\n图片暂不可用，已返回文字内容。")

    async def about(self, context, *, image_available=True):
        async def public(spec):
            scene = context.scene.kind
            return (
                scene in spec.scopes
                and spec.required_role(scene) == Role.EVERYONE
                and context.command_allowed is not None
                and await context.command_allowed(spec)
            )

        commands = await self.catalog.visible(public)
        counts = Counter(spec.path[0] if len(spec.path) > 1 else "" for spec in commands)
        sections = [
            {"name": item["summary"], "help": "/help " + item["name"], "count": counts[item["name"]]}
            for item in self.catalog.directory_index(commands)
            if len(item["path"]) == 1
        ]
        if counts[""]:
            sections.append({"name": "通用指令", "help": "/help", "count": counts[""]})
        title = f"OBot · v{__version__}"
        text = "\n".join(
            [
                title,
                f"本会话有 {len(commands)} 条公开指令",
                *(f"{section['name']} · {section['count']} 条 · {section['help']}" for section in sections),
            ]
        )
        model = {"version": __version__, "count": len(commands), "sections": sections}
        return await self._reply(context.actor, "about", model, title, text, image_available)

    async def external_status(self, context, *, image_available=True):
        try:
            page = await self.uptime.current()
        except ExpiredStatus:
            return (EXPIRED,)
        except UpstreamError:
            return ("暂时无法获取外部服务状态，请稍后重试。",)
        if page is None:
            return ("暂未配置公开的外部服务监测页。",)
        if not page.monitors:
            return ("外部监测页没有可公开展示的服务。",)
        if not self.uptime.fresh(page):
            return (EXPIRED,)
        fetched = datetime.fromtimestamp(page.fetched_at, ZoneInfo("Asia/Shanghai")).strftime(
            "%Y/%m/%d %H:%M:%S"
        )
        title = "外部服务状态 · UptimeRobot"
        counts = Counter(item.status for item in page.monitors)
        summary = " · ".join(
            f"{status} {counts[status]}" for status in ("异常", "暂停", "未知", "正常") if counts[status]
        )
        text = "\n".join(
            [
                title,
                f"获取于 {fetched}（北京时间）",
                summary,
                *(f"{item.label} · {item.status}" for item in page.monitors),
            ]
        )
        model = {"fetched": fetched, "summary": summary, "monitors": [asdict(item) for item in page.monitors]}
        messages = await self._reply(context.actor, "uptime", model, title, text, image_available)
        return messages if self.uptime.fresh(page) else (EXPIRED,)
