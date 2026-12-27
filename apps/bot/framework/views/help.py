"""Render the already-authorized catalog, splitting only at complete commands."""

import re
from dataclasses import dataclass, replace

from .layout import MAX_EDGE, MAX_PIXELS, split_columns
from .sections import heading
from .takumi import TakumiBackend, view

COLUMNS = 4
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
    header: int
    sizes: tuple[int, ...]

    @property
    def height(self):
        return self.header + sum(self.sizes) + ITEM_GAP * (len(self.sizes) - 1)

    def fragment(self, start, stop=None):
        return replace(self, commands=self.commands[start:stop], sizes=self.sizes[start:stop])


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


def _categories(renderer, groups):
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
        header = next(heights) + 48
        yield Category(title, label, tuple(commands), header, tuple(next(heights) for _ in commands))


def _flow(categories, limit, *, keep_whole=False):
    """Continue a category in the next column, counting its heading on each fragment."""
    columns = []
    used = 0
    for group in categories:
        if keep_whole and used and limit - used - CATEGORY_GAP < group.height <= limit:
            used = 0
        start = 0
        for index, size in enumerate(group.sizes):
            gap = ITEM_GAP if index else CATEGORY_GAP + group.header
            if used and used + gap + size > limit:
                if index:
                    columns[-1].append(group.fragment(start, index))
                used = 0
                start = index
            if not used:
                columns.append([])
                gap = group.header
            used += gap + size
        columns[-1].append(group.fragment(start))
    return columns


def _columns(categories, capacity):
    # Keep the original whole-category layout whenever it fits in one image.
    whole = split_columns(categories, COLUMNS, lambda g: g.height, CATEGORY_GAP)
    if all(sum(g.height for g in col) + CATEGORY_GAP * (len(col) - 1) <= capacity for col in whole):
        return whole

    # First minimize page count, then minimize the tallest column across those pages.
    low = max(group.header + max(group.sizes) for group in categories)
    if low > capacity:
        raise ValueError("Help entry exceeds image size limit")
    high = capacity
    slots = len(_flow(categories, capacity))
    slots = ((slots + COLUMNS - 1) // COLUMNS) * COLUMNS
    while low < high:
        middle = (low + high) // 2
        if len(_flow(categories, middle)) <= slots:
            high = middle
        else:
            low = middle + 1
    # Avoid splitting short categories when it costs neither a page nor extra height.
    whole = _flow(categories, low, keep_whole=True)
    return whole if len(whole) <= slots else _flow(categories, low)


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
        columns = _columns(list(_categories(renderer, model["groups"])), capacity)
        pages = [columns[i : i + COLUMNS] for i in range(0, len(columns), COLUMNS)]
        return options, pages

    def pages(self, renderer, model):
        options, pages = self.layout(renderer, model)
        for number, columns in enumerate(pages, 1):
            body = view("help/book.html", columns=columns)
            yield renderer.card(body, **options, page=number, total=len(pages))
