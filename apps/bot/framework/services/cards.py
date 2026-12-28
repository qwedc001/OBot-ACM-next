"""Traditional colours, QR data and recipes. Rendering remains optional."""

import asyncio
import json
import random
import re
from colorsys import rgb_to_hsv
from dataclasses import dataclass

from ..clients.artifacts import ArtifactUnavailable
from ..clients.jobs import QueueClosed, QueueFull
from ..messages import Image, Message, Text
from ..paths import PROJECT_ROOT
from ..recipes import find_recipe
from ..views.tools import ColorBackend, QrBackend, RecipeBackend
from .base import Service

SCHEMES = {
    **dict.fromkeys(
        "cn zh chi chinese chinese-traditional 中 中国 中国传统 中国色 中国传统色 中国传统颜色".split(),
        ("chinese_traditional", "中国传统色"),
    ),
    **dict.fromkeys(
        "jp ja japanese rb nippon nippon-traditional 日 日本 日本传统 日本色 日本传统色 日本传统颜色".split(),
        ("nippon_traditional", "日本传统色"),
    ),
}
MAX_QR_BYTES = 1024


def _color(file, label):
    with file.open("rb") as source:
        data = source.read(262145)
    if len(data) > 262144:
        raise ValueError("Colour list exceeds limit")
    rows = json.loads(data.decode("utf-8"))
    if (
        not isinstance(rows, list)
        or not rows
        or not all(
            isinstance(row, dict)
            and all(
                isinstance(row.get(k), str) and 0 < len(row[k].strip()) <= limit
                for k, limit in (("id", 32), ("name", 12), ("color", 7))
            )
            and re.fullmatch("#[a-fA-F0-9]{6}", row["color"])
            for row in rows
        )
    ):
        raise ValueError("Invalid colour data")
    row = random.choice(rows)
    rgb = bytes.fromhex(row["color"][1:])
    hue, saturation, value = rgb_to_hsv(*(component / 255 for component in rgb))
    return {
        "name": row["name"],
        "id": row["id"],
        "source": label,
        "hex": row["color"].upper(),
        "rgb": ", ".join(map(str, rgb)),
        "hsv": f"{round(hue * 360)}°, {round(saturation * 100)}%, {round(value * 100)}%",
    }


@dataclass(frozen=True)
class CardReply:
    """One selection, with a text representation even when images are available."""

    text: str
    pages: tuple[Message, ...] = ()


class CardService(Service):
    dependencies = ("clients.renderer",)

    @classmethod
    def build(cls, container):
        root = container.data_dir or container.settings.obot_data_dir
        return cls(container.clients.renderer, root / "resources/HowToCook/dishes")

    def __init__(self, renderer, dishes, colors=PROJECT_ROOT / "third-party/obot-color-rand"):
        self.renderer, self.dishes, self.colors = renderer, dishes, colors
        renderer.register("color", ColorBackend())
        renderer.register("qr", QrBackend())
        renderer.register("recipe", RecipeBackend())

    async def _reply(self, actor, kind, model, caption, fallback, images) -> CardReply:
        if images:
            try:
                pages = await self.renderer.render_pages(actor, kind, model)
                replies = []
                for n, page in enumerate(pages, 1):
                    data = await self.renderer.artifacts.read(actor, page.id)
                    count = f" · {n}/{len(pages)}" if len(pages) > 1 else ""
                    replies.append(
                        Message(Text(caption + count), Image(data, allow_transform=kind == "recipe"))
                    )
                return CardReply(fallback, tuple(replies))
            except (ImportError, OSError, ValueError, QueueClosed, QueueFull, ArtifactUnavailable):
                pass
        return CardReply(fallback)

    async def color(self, actor, scheme="", *, images=True) -> CardReply:
        key = scheme.strip().casefold().replace("_", "-")
        selected = SCHEMES.get(key or "zh")
        if selected is None:
            return CardReply("请选择中国传统色（zh）或日本传统色（jp）。")
        filename, label = selected
        try:
            card = await asyncio.to_thread(_color, self.colors / (filename + ".json"), label)
        except (OSError, ValueError, RecursionError):
            return CardReply("传统色数据不可用，请联系管理员检查颜色子模块。")
        caption = (
            f"{label} · {card['name']} {card['id']}\nHEX {card['hex']}\nRGB {card['rgb']}\nHSV {card['hsv']}"
        )
        return await self._reply(actor, "color", card, caption, caption, images)

    async def qr(self, actor, text, *, images=True) -> CardReply:
        if not text.strip():
            return CardReply("请输入要转化为二维码的内容。")
        if len(text.encode("utf-8")) > MAX_QR_BYTES:
            return CardReply(f"二维码内容最多 {MAX_QR_BYTES} 个 UTF-8 字节。")
        return await self._reply(
            actor, "qr", {"text": text}, "二维码", "当前无法发送二维码图片，请稍后重试。", images
        )

    async def link(self, actor, text: str, url: str | None, *, images=True) -> CardReply:
        """The renderer receives just the public URL, never the account or binding message."""
        if not url or not url.startswith("https://") or len(url.encode("utf-8")) > MAX_QR_BYTES:
            return CardReply(text)
        return await self._reply(actor, "qr", {"text": url}, text, text, images)

    async def cook(self, actor, query="", *, images=True) -> CardReply:
        try:
            dish = await asyncio.to_thread(find_recipe, self.dishes, query)
        except (OSError, ValueError, RuntimeError):
            return CardReply("菜谱文件不可用或超出限制，请联系管理员检查菜谱库。")
        if isinstance(dish, str):
            return CardReply(dish)
        title = f"菜谱 · {dish.name}"
        return await self._reply(
            actor,
            "recipe",
            {"name": dish.name, "lines": dish.lines},
            title,
            "\n".join((title, *dish.lines)),
            images,
        )
