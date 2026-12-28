"""The original uiGradients order, with independent immutable colour choices."""

import json
import random
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

ASSETS = Path(__file__).with_name("assets")


@dataclass(frozen=True)
class Gradient:
    name: str
    colors: tuple[str, ...]

    def __post_init__(self):
        if len(self.colors) not in (2, 3) or not all(
            re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in self.colors
        ):
            raise ValueError("Invalid gradient")


def luminance(color: str) -> float:
    red, green, blue = bytes.fromhex(color[1:])
    return (0.299 * red + 0.587 * green + 0.114 * blue) / 255


@cache
def gradients() -> tuple[Gradient, ...]:
    rows = json.loads((ASSETS / "ui-gradient.json").read_text(encoding="utf-8"))
    return tuple(Gradient(f"#{i} {row['name']}", tuple(row["colors"])) for i, row in enumerate(rows, 1))


def pick_gradient(*, dark=False) -> Gradient:
    # Weight each direction independently, including the help card's brightness filter.
    choices = [
        (item.name, colors)
        for item in gradients()
        for colors in (item.colors, item.colors[::-1])
        if not dark or luminance(colors[-1]) <= 0.75
    ]
    return Gradient(*random.choice(choices))
