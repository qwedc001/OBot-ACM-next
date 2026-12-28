"""Render the already-authorized catalog, splitting only at complete commands."""

import re
from dataclasses import dataclass

from .layout import MAX_EDGE, MAX_PIXELS, split_columns
from .sections import heading
from .takumi import TakumiBackend, view

WIDTH = 4496
MAX_HEIGHT = min(MAX_EDGE, MAX_PIXELS // WIDTH)
CATEGORY_GAP = 136
ITEM_GAP = 64
TIPS = "实线参数必填，虚线参数选填"
PARAM = re.compile(r"(<[^<>\n]+>|\[[^\[\]\n]+\])")
STYLE = "help/book.css"


@dataclass(frozen=True)
class Category:
    title: str
    label: str
    commands: tuple
    height: int


def usage_parts(usage):
    parts = []
    for token in PARAM.split(usage):
        if not token.strip():
            continue
        if PARAM.fullmatch(token):
            parts.append((token[1:-1], "param required" if token[0] == "<" else "param optional"))
        else:
            parts.append((token.strip(), ""))
    return parts


def command_block(command):
    prefix = "" if command["mode"] == "keyword" else "/"
    lines = [command["summary"]]
    if command["aliases"]:
        lines.append("别名：" + "、".join(prefix + alias for alias in command["aliases"]))
    if command["examples"]:
        lines.append("示例：" + "；".join(command["examples"]))
    return view(
        "help/command.html",
        parts=usage_parts(command["usage"] or prefix + command["name"]),
        permission={"superuser": "超管", "group_admin": "群管"}.get(command.get("permission")),
        lines=lines,
    )


def _categories(renderer, groups, capacity):
    blocks = []
    for group in groups:
        title = f"{group['name']} · {group['summary']}"
        label = view("help/category.html", title=title)
        commands = [(command["id"], command_block(command)) for command in group["commands"]]
        if commands:
            blocks.append((title, label, commands))
    elements = [part for _, label, commands in blocks for part in [label, *(html for _, html in commands)]]
    heights = iter(renderer.measure_blocks(elements, width=916, stylesheet=STYLE, dark=True))
    for title, label, commands in blocks:
        height = base = next(heights) + 48
        pending = []
        for command in commands:
            size = next(heights)
            if base + size > capacity:
                raise ValueError("Help entry exceeds image size limit")
            if pending and height + ITEM_GAP + size > capacity:
                yield Category(title, label, tuple(pending), height)
                pending, height = [], base
            height += size + (ITEM_GAP if pending else 0)
            pending.append(command)
        yield Category(title, label, tuple(pending), height)


def _columns(categories):
    return split_columns(categories, 4, lambda group: group.height, CATEGORY_GAP)


class HelpBackend(TakumiBackend):
    def layout(self, renderer, model):
        gradient = renderer.gradient(dark=True)
        options = dict(
            title=heading("Help", "指令帮助", "Command Instructions for OBot"),
            tips=TIPS,
            width=WIDTH,
            dark=True,
            gradient=gradient,
            stylesheet=STYLE,
        )
        empty = renderer.prepare(view("help/book.html", columns=[]), **options)
        capacity = MAX_HEIGHT - empty.height
        pages, pending = [], []
        for group in _categories(renderer, model["groups"], capacity):
            trial = _columns([*pending, group])
            if any(
                sum(item.height for item in col) + CATEGORY_GAP * (len(col) - 1) > capacity for col in trial
            ):
                pages.append(_columns(pending))
                pending = []
            pending.append(group)
        if pending:
            pages.append(_columns(pending))
        return options, pages

    def pages(self, renderer, model):
        options, pages = self.layout(renderer, model)
        for number, columns in enumerate(pages, 1):
            body = view("help/book.html", columns=columns)
            yield renderer.card(body, **options, page=number, total=len(pages))
