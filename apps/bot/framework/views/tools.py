"""Build the original rounded QR modules and safe recipe presentation data."""

from itertools import groupby

from .gradients import Gradient, luminance
from .takumi import TakumiBackend, view


def _run(matrix, row, left, right):
    """Round only exposed corners. The four-module quiet zone bounds the neighbors."""
    top, bottom = matrix[row - 1], matrix[row + 1]
    nw, ne = not top[left], not top[right - 1]
    sw, se = not bottom[left], not bottom[right - 1]
    # Two SVG units per module keep half-cell radii integral.
    x, end, y = 2 * left, 2 * right, 2 * row
    return "".join(
        (
            f"M{x + nw} {y}H{end - ne}",
            f"Q{end} {y} {end} {y + 1}" if ne else "",
            f"V{y + 2 - se}",
            f"Q{end} {y + 2} {end - 1} {y + 2}" if se else "",
            f"H{x + sw}",
            f"Q{x} {y + 2} {x} {y + 1}" if sw else "",
            f"V{y + nw}",
            f"Q{x} {y} {x + 1} {y}" if nw else "",
            "z",
        )
    )


def qr_symbol(text: str, max_size: int, *, swatch=False) -> dict:
    from qrcode import QRCode
    from qrcode.constants import ERROR_CORRECT_L, ERROR_CORRECT_M

    code = QRCode(error_correction=ERROR_CORRECT_L if swatch else ERROR_CORRECT_M, border=4)
    code.add_data(text.encode("utf-8"), optimize=0)
    matrix = code.get_matrix()
    side = len(matrix)
    runs = []
    for y, row in enumerate(matrix):
        x = 0
        for dark, cells in groupby(row):
            width = sum(1 for _ in cells)
            if dark:
                runs.append(_run(matrix, y, x, x + width))
            x += width
    return {"side": side * 2, "pixels": side * (max_size // side), "path": "".join(runs)}


class QrBackend(TakumiBackend):
    def pages(self, renderer, model):
        code = qr_symbol(model["text"], 916)
        body = view("tools/qr.html", code=code)
        paper = Gradient("QR Code", ("#ffffff", "#ffffff"))
        yield renderer.card(
            body, width=code["pixels"], gradient=paper, stylesheet="tools/qr.css", detail="QR Code"
        )


class ColorBackend(TakumiBackend):
    def pages(self, renderer, model):
        color = model["hex"]
        gradient = Gradient(model["name"], (color, color))
        code = qr_symbol("https://gradients.app/zh/color/" + color[1:].lower(), 296, swatch=True)
        dark = luminance(color) <= 0.502
        body = view("tools/color.html", color=model, code=code, ink="#fcfcfc" if dark else "#121212")
        yield renderer.card(
            body,
            width=1664,
            dark=dark,
            gradient=gradient,
            stylesheet="tools/color.css",
            detail=model["source"],
        )


def recipe_rows(lines):
    for line in lines:
        kind = "paragraph"
        if line.startswith(("## ", "### ", "#### ")):
            kind = "title" if line.startswith("## ") else "subheading"
            line = line.lstrip("# ")
        elif line.startswith(("- ", "* ")):
            kind = "ingredient"
            line = "• " + line[2:]
        elif line.partition(". ")[0].isdigit() and ". " in line:
            kind = "step"
        line = line.replace("`", "")
        for offset in range(0, len(line), 180):
            yield kind, line[offset : offset + 180]


class RecipeBackend(TakumiBackend):
    def pages(self, renderer, model):
        pages = renderer.paginate(
            list(recipe_rows(model["lines"])),
            lambda rows: view("tools/recipe.html", rows=rows),
            title=model["name"],
            width=1088,
            stylesheet="tools/recipe.css",
            tips="菜谱来自 Anduin2017/HowToCook 开源项目，祝你好运",
            detail="HowToCook",
        )
        for number, page in enumerate(pages, 1):
            if number > 6:
                raise ValueError("Too many recipe pages")
            yield page
