"""Trusted icon masks and headings shared by the OBot views."""

from base64 import b64encode
from functools import cache

from .gradients import ASSETS
from .takumi import view


@cache
def _icons():
    return {path.stem: path for path in ASSETS.glob("*.png")}


@cache
def _mask(path):
    return b64encode(path.read_bytes()).decode("ascii")


def icon(name, size):
    icons = _icons()
    path = icons.get("NowCoder" if name == "牛客" else name, icons["Dot"])
    return view(
        "shared/icon.html",
        size=size,
        mask=_mask(path),
    )


def heading(symbol, title, subtitle, summary=""):
    return view(
        "shared/heading.html",
        symbol=icon(symbol, 102),
        title=title,
        subtitle=subtitle,
        summary=summary,
    )
