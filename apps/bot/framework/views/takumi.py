"""Worker-local HTML cards. Importing a backend does not import native libraries."""

from base64 import b64encode
from dataclasses import dataclass
from functools import cache, lru_cache
from io import BytesIO
from math import ceil
from pathlib import Path
from struct import unpack_from

from ..clients.renderer import RenderedImage
from .footer import CardFooter
from .gradients import ASSETS, Gradient, pick_gradient
from .layout import MAX_EDGE, fits


@cache
def _environment():
    from jinja2 import Environment, StrictUndefined

    return Environment(autoescape=True, undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)


@lru_cache(maxsize=32)
def _compile(source: str):
    return _environment().from_string(source)


def template(source: str, **values):
    """Use static, developer-authored templates. Plain strings are always escaped."""
    from markupsafe import Markup

    return Markup(_compile(source).render(**values))


@cache
def _card_template():
    return Path(__file__).with_name("card.html").read_text(encoding="utf-8")


@dataclass(frozen=True)
class _Page:
    document: object
    width: int
    height: int

    @property
    def fits(self):
        return fits(self.width, self.height)


class Engine:
    """One native renderer per worker invocation, shared by all pages of that job."""

    def __init__(self):
        from takumi_py import FontResource, Renderer

        self._renderer = Renderer(load_default_fonts=False, cache_max_bytes=16 * 1024 * 1024)
        directory = ASSETS / "na1co-sans" / "ttf"
        for weight, face in ((500, "Medium"), (700, "Bold"), (900, "Black")):
            path = directory / f"Na1coSans-{face}.ttf"
            self._renderer.register_font(FontResource(path.read_bytes(), name="Na1coSans", weight=weight))
        self._gradients = {}

    def gradient(self, *, dark=False) -> Gradient:
        if dark not in self._gradients:
            self._gradients[dark] = pick_gradient(dark=dark)
        return self._gradients[dark]

    @staticmethod
    def image(data: bytes, max_side: int = 512) -> str:
        """Accept raster bytes only, never a URL or untrusted SVG/HTML."""
        from PIL import Image

        if not data or len(data) > 8 * 1024 * 1024 or not 0 < max_side <= 2048:
            raise ValueError("Invalid image input")
        with Image.open(BytesIO(data), formats=("PNG", "JPEG", "GIF", "WEBP")) as source:
            if source.width * source.height > 4 * 1024 * 1024:
                raise ValueError("Image input exceeds pixel budget")
            source.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            output = BytesIO()
            source.convert("RGBA").save(output, format="PNG")
        return "data:image/png;base64," + b64encode(output.getbuffer()).decode("ascii")

    def prepare(
        self,
        body,
        *,
        title="",
        width=1172,
        detail="",
        dark=False,
        tips="",
        gradient=None,
        css="",
        page=1,
        total=1,
    ) -> _Page:
        """Measure the same compiled document used for drawing, including its footer."""
        from markupsafe import Markup

        if not 256 < width <= MAX_EDGE:
            raise ValueError("Invalid card width")
        gradient = gradient or self.gradient(dark=dark)
        html = template(
            _card_template(),
            body=body,
            title=title,
            tips=tips,
            width=width,
            dark=dark,
            colors=gradient.colors,
            veil="#090909ee" if dark else "#ffffffb2",
            credits=CardFooter.lines(detail or f"配色 {gradient.name}", page=page, total=total),
            css=Markup(css),  # Static styles supplied by the backend only.
        )
        doc = self._renderer.compile_html(html)
        node = self._renderer.measure_compiled(
            doc.node, stylesheets=doc.stylesheets, width=width, height=None, lang="zh-CN"
        )
        return _Page(doc, width, ceil(node.height))

    def draw(self, page: _Page) -> RenderedImage:
        if not page.fits:
            raise ValueError("Card exceeds image size limit")
        doc = page.document
        png = self._renderer.render_compiled(
            doc.node, stylesheets=doc.stylesheets, width=page.width, height=None, lang="zh-CN", format="png"
        )
        width, height = unpack_from(">II", png, 16)
        if width != page.width or height > page.height or not fits(width, height):
            raise ValueError("Unexpected card dimensions")
        return RenderedImage(png, "image/png", width, height)

    def card(self, body, **options) -> RenderedImage:
        return self.draw(self.prepare(body, **options))

    def paginate(self, items, make_body, **options):
        """Split ordered rows at complete entries. A single oversized entry fails safely."""
        if not items:
            raise ValueError("No entries to draw")
        start = 0
        while start < len(items):
            stop = len(items)
            page = self.prepare(make_body(items[start:stop]), **options)
            if not page.fits:
                good, bad = start, stop
                while good + 1 < bad:
                    middle = (good + bad) // 2
                    trial = self.prepare(make_body(items[start:middle]), **options)
                    if trial.fits:
                        good, page = middle, trial
                    else:
                        bad = middle
                if good == start:
                    raise ValueError("Entry exceeds image size limit")
                stop = good
            yield self.draw(page)
            start = stop


class TakumiBackend:
    """Only this importable descriptor and the plain input model cross the process boundary."""

    def pages(self, engine, model):
        raise NotImplementedError

    def render_pages(self, model):
        return self.pages(Engine(), model)

    def render(self, model):
        pages = iter(self.render_pages(model))
        page = next(pages, None)
        if page is None or next(pages, None) is not None:
            raise ValueError("Expected a single page")
        return page
