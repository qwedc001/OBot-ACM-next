"""OBot card layout and pagination. Backends receive a worker-local CardRenderer."""

import re
from functools import cache, lru_cache
from itertools import pairwise
from math import ceil
from pathlib import Path

from ..clients.renderer import RenderedImage
from ..rendering.engine import Engine, raster_image
from .footer import CardFooter
from .gradients import ASSETS, Gradient, pick_gradient
from .layout import CardLayout

TEMPLATES = Path(__file__).with_name("templates").resolve()
DEFAULT_WIDTH = CardLayout.width(1)


@cache
def _environment():
    from jinja2 import Environment, FileSystemLoader, StrictUndefined

    environment = Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.globals["layout"] = CardLayout
    return environment


@lru_cache(maxsize=128)
def _path(name: str, extension: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*[.]" + extension, name):
        raise ValueError("Invalid view path")
    file = (TEMPLATES / name).resolve()
    if not file.is_relative_to(TEMPLATES) or not file.is_file():
        raise ValueError("Unknown view")
    return name


def view(name: str, /, **values):
    """Only developer-authored files are templates. Values are never re-parsed."""
    from markupsafe import Markup

    return Markup(_environment().get_template(_path(name, "html")).render(**values))


class CardRenderer:
    """Supply the shared OBot canvas to the view's escaped body and stylesheet."""

    image = staticmethod(raster_image)

    def __init__(self):
        directory = ASSETS / "na1co-sans" / "ttf"
        self._engine = Engine(
            ("Na1coSans", weight, directory / f"Na1coSans-{face}.ttf")
            for weight, face in ((500, "Medium"), (700, "Bold"), (900, "Black"))
        )
        self._gradients = {}

    def gradient(self, *, dark=False) -> Gradient:
        if dark not in self._gradients:
            self._gradients[dark] = pick_gradient(dark=dark)
        return self._gradients[dark]

    def optional_image(self, data, *, max_side=512):
        from PIL import Image

        if not data:
            return None
        try:
            return self.image(data, max_side)
        except (OSError, ValueError, Image.DecompressionBombError):
            return None

    def text_width(self, value, size):
        return self._engine.measure(view("shared/width.html", value=value, size=size)).width

    def fit_size(self, values, width, size, minimum):
        """Keep a shared weight and size for a row of metrics. Wrap if the minimum still overflows."""
        widest = max((self.text_width(value, size) for value in values), default=0)
        return size if widest <= width else max(minimum, int(size * width / widest))

    def measure_blocks(self, blocks, *, width, stylesheet="", dark=False):
        """Measure independent sections at their view's column width in one layout pass."""
        if not blocks:
            return []
        html = view(
            "shared/measure.html",
            blocks=blocks,
            dark=dark,
            width=width,
            colors=self.gradient(dark=dark).colors,
            veil="#090909ee" if dark else "#ffffffb2",
            stylesheet=_path(stylesheet, "css") if stylesheet else "",
        )
        root = self._engine.measure(html, width=width)
        # Keep the template contract explicit. Extra wrappers must not silently
        # make a whole column look like one item.
        (body,) = root.children
        (main,) = body.children
        nodes = main.children
        if len(nodes) != len(blocks):
            raise ValueError("Each block must have a single root element")
        return [ceil(node.height) for node in nodes]

    def prepare(
        self,
        body,
        *,
        title="",
        width=DEFAULT_WIDTH,
        detail="",
        dark=False,
        tips="",
        gradient=None,
        stylesheet="",
        page=1,
        total=1,
    ):
        gradient = gradient or self.gradient(dark=dark)
        html = view(
            "shared/card.html",
            body=body,
            title=title,
            tips=tips,
            width=width,
            dark=dark,
            colors=gradient.colors,
            veil="#090909ee" if dark else "#ffffffb2",
            credits=CardFooter.lines(detail or f"配色 {gradient.name}", page=page, total=total),
            stylesheet=_path(stylesheet, "css") if stylesheet else "",
        )
        return self._engine.prepare(html, width)

    def draw(self, page):
        return self._engine.draw(page)

    def card(self, body, **options) -> RenderedImage:
        return self.draw(self.prepare(body, **options))

    def paginate(self, items, make_body, **options):
        """Split ordered rows at complete entries. A single oversized entry fails safely."""
        yield from self.flow(items, lambda rows: self.prepare(make_body(rows), **options))

    def flow(self, items, prepare, *, layout_breaks=None):
        """Search longest prefixes within each layout, from widest to narrowest.

        A view can supply increasing prefix lengths at which it changes columns.
        Adding an entry can reduce height at those boundaries, so binary search
        is valid only between consecutive breaks.
        """
        if not items:
            raise ValueError("No entries to draw")
        while items:
            breaks = layout_breaks(items) if layout_breaks else ()
            bounds = (1, *breaks, len(items) + 1)
            for stop, first in pairwise(reversed(bounds)):
                good, bad = first - 1, stop
                while good + 1 < bad:
                    # Try the entire range first so ordinary replies take one pass.
                    middle = bad - 1 if bad == stop else (good + bad) // 2
                    trial = prepare(items[:middle])
                    if trial.fits:
                        good, page = middle, trial
                    else:
                        bad = middle
                if good >= first:
                    yield self.draw(page)
                    items = items[good:]
                    break
            else:
                raise ValueError("Entry exceeds image size limit")


class TakumiBackend:
    """Only this importable descriptor and the plain input model cross the process boundary."""

    def pages(self, renderer: CardRenderer, model):
        raise NotImplementedError

    def render_pages(self, model):
        return self.pages(CardRenderer(), model)

    def render(self, model):
        pages = iter(self.render_pages(model))
        page = next(pages, None)
        if page is None or next(pages, None) is not None:
            raise ValueError("Expected a single page")
        return page
