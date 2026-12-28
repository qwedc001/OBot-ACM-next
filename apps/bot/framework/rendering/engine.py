"""Isolated Takumi primitives. No template, palette, footer, or queue policy."""

from base64 import b64encode
from dataclasses import dataclass
from io import BytesIO
from math import ceil
from struct import unpack_from

from ..clients.renderer import RenderedImage
from .limits import MAX_EDGE, fits


def raster_image(data: bytes, max_side: int = 512) -> str:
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


@dataclass(frozen=True)
class Page:
    document: object
    width: int
    height: int

    @property
    def fits(self):
        return fits(self.width, self.height)


class Engine:
    """One renderer owned by one worker. Native objects never leave this process."""

    def __init__(self, fonts):
        from takumi_py import FontResource, Renderer

        self._renderer = Renderer(load_default_fonts=False, cache_max_bytes=16 * 1024 * 1024)
        for family, weight, path in fonts:
            self._renderer.register_font(FontResource(path.read_bytes(), name=family, weight=weight))

    def measure(self, html, *, width=None):
        if width is not None and not 0 < width <= MAX_EDGE:
            raise ValueError("Invalid canvas width")
        return self._renderer.measure_html(html, width=width, height=None, lang="zh-CN")

    def prepare(self, html, width) -> Page:
        if not 0 < width <= MAX_EDGE:
            raise ValueError("Invalid canvas width")
        doc = self._renderer.compile_html(html)
        node = self._renderer.measure_compiled(
            doc.node, stylesheets=doc.stylesheets, width=width, height=None, lang="zh-CN"
        )
        return Page(doc, width, ceil(node.height))

    def draw(self, page: Page) -> RenderedImage:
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
