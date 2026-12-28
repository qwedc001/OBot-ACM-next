"""Read a pinned, text-only HowToCook checkout from the operator's data directory."""

import random
import re
from dataclasses import dataclass
from pathlib import Path

MAX_RECIPES = 2000
MAX_CHOICES = 12
MAX_LENGTH = 6000


@dataclass(frozen=True)
class Recipe:
    name: str
    lines: tuple[str, ...]


def _dishes(root: Path):
    files = []
    for path in root.rglob("*.md"):
        if not path.is_file() or not path.resolve().is_relative_to(root):
            continue
        if len(files) >= MAX_RECIPES or len(path.stem) > 64:
            raise ValueError("Recipe index exceeds limit")
        files.append(path)
    return sorted(files, key=lambda p: (p.stem.casefold(), p.parts))


def _lines(file: Path):
    with file.open("rb") as source:
        data = source.read(32769)
    if len(data) > 32768:
        raise ValueError("Recipe exceeds limit")
    text = re.sub(r"<!--.*?-->", "", data.decode("utf-8-sig"), flags=re.DOTALL)
    # Keep headings and lists. Do not follow remote images, links or filesystem references.
    text = re.sub(r"!\[[^\]]*\]\([^\n)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^\n)]*\)", r"\1", text)
    text = re.sub(r"<img\b[^>]*>", "", text, flags=re.I)
    lines = tuple(
        s for line in text.splitlines() if (s := line.strip()) and not s.startswith("# ") and s != "---"
    )
    if not lines or len(lines) > 240 or len(text) > MAX_LENGTH:
        raise ValueError("Recipe has no content or exceeds limit")
    return lines


def find_recipe(root: Path, query: str) -> Recipe | str:
    query = query.strip()
    if len(query) > 64:
        return "菜名和序号请控制在 64 个字符以内。"
    files = _dishes(root.resolve())
    if not files:
        return "菜谱库为空，请联系管理员安装 HowToCook 菜谱。"
    if not query:
        file = random.choice(files)
    else:
        name, _, index = query.rpartition(" ")
        if (
            not name
            or not re.fullmatch(r"[0-9]+", index)
            or any(p.stem.casefold() == query.casefold() for p in files)
        ):
            name, index = query, ""
        key = name.strip().casefold()
        matches = [p for p in files if p.stem.casefold() == key] or [
            p for p in files if key in p.stem.casefold()
        ]
        if not matches:
            return "找不到这道菜，试试更短的关键词，或用 /cook 随机选一道。"
        if index:
            number = int(index)
            if not 1 <= number <= min(MAX_CHOICES, len(matches)):
                return "序号超出本次搜索范围，请按列表中的序号选择。"
            file = matches[number - 1]
        elif len(matches) == 1:
            file = matches[0]
        else:
            items = [f"{i}. {p.stem}（{p.parent.name[:24]}）" for i, p in enumerate(matches[:MAX_CHOICES], 1)]
            more = "，更多结果请缩小范围" if len(matches) > MAX_CHOICES else ""
            return "\n".join([f"找到 {len(matches)} 道菜{more}，用 /cook {name.strip()} 序号 选择。", *items])
    return Recipe(file.stem, _lines(file))
