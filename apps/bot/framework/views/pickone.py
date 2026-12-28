"""Collect sorted category and preview data before splitting complete grid rows."""

import colorsys
from datetime import datetime
from math import sqrt

from .gradients import Gradient
from .sections import heading
from .takumi import TakumiBackend, view

WIDTH = 3392
SPECTRUM = Gradient("Rainbow spectrum: red to purple", ("#F2F2F2", "#F2F2F2"))
TIPS = "发送 /来只 加类别关键词或别名即可随机获取表情包，支持模糊匹配与多候选挑选."


def _hue(ratio, low, high):
    """Preserve the original rainbow and its luminance ranges for tint and ink."""
    rgb = colorsys.hsv_to_rgb(285 * ratio / 360, 0.76, 1.0)
    level = sum(channel * weight for channel, weight in zip(rgb, (0.299, 0.587, 0.114), strict=True))
    if level > high:
        rgb = [v * high / level for v in rgb]
    elif level < low:
        rgb = [v + (1 - v) * (low - level) / (1 - level) for v in rgb]
    return "#" + "".join(f"{round(channel * 255):02x}" for channel in rgb)


def categories(items):
    from pypinyin import Style, lazy_pinyin

    ordered = sorted(items, key=lambda item: "".join(lazy_pinyin(item["label"], style=Style.NORMAL)).lower())
    maximum = max((item["image_count"] for item in items), default=0)
    for index, item in enumerate(ordered):
        label, key, count = item["label"], item["command_key"], item["image_count"]
        ratio = index / max(1, len(items) - 1)
        keys = dict.fromkeys([key, *item["keys"]])
        yield dict(
            key=key,
            label=label,
            count=count,
            aliases=[value for value in keys if value.strip().casefold() != label.strip().casefold()],
            ink=_hue(ratio, 0.26, 0.36),
            tint=_hue(ratio, 0.50, 0.66),
            percentage=round(100 * sqrt(count / maximum), 3) if maximum else 0,
        )


def _summary(item):
    if item["likes"] or item["comments"] or item["pickup_times"]:
        return f"{item['likes']} 赞 · {len(item['comments'])} 评 · 提起 {item['pickup_times']} 次"
    if item.get("add_time"):
        return f"添加于 {datetime.fromtimestamp(item['add_time']):%y/%m/%d}"
    return "暂无互动记录"


def _preview(renderer, model):
    key = model.get("category_key", "preview")
    catalog = model.get("categories") or [
        dict(
            label=model["title"].removesuffix(" · 预览"),
            command_key=key,
            image_count=len(model["items"]),
            keys=[],
        )
    ]
    category = next((item for item in categories(catalog) if item["key"] == key), None)
    if category is None:
        raise ValueError("Preview category is unavailable")
    label = category["label"]
    title = heading(
        "Pick-One", f"表情包预览 - {label}", f"PickOne Preview - {label}", f"共 {category['count']} 只"
    )
    tips = f"发送 /来只 {key} 获取本类别表情包，/预览来只 {key} 加 ID 前缀可直接获取指定表情包."
    cards = [
        dict(
            hash_id=item["hash_id"],
            summary=_summary(item),
            image=renderer.optional_image(item.get("thumbnail")),
        )
        for item in model["items"]
    ]
    return cards, title, tips, category


class PickOneBackend(TakumiBackend):
    def pages(self, renderer, model):
        if model.get("preview"):
            cards, title, tips, category = _preview(renderer, model)
            layout = "pickone/preview.html"
        else:
            cards = list(categories(model["items"]))
            count = sum(item["count"] for item in cards)
            title = heading(
                "Pick-One",
                "表情包图鉴",
                "PickOne Collection of OBot. Just Currently",
                f"{len(cards)} 个类别 · {count} 只表情包",
            )
            tips, category = TIPS, None
            layout = "pickone/collection.html"
        rows = [cards[i : i + 4] for i in range(0, len(cards), 4)]
        yield from renderer.paginate(
            rows,
            lambda group: view(layout, rows=group, category=category),
            title=title,
            tips=tips,
            width=WIDTH,
            stylesheet="pickone/grid.css",
            gradient=SPECTRUM,
            detail=SPECTRUM.name,
        )
