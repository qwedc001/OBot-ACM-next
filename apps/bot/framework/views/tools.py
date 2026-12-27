"""Turn QR modules into a single vector path. All card layout lives in the templates."""

from itertools import groupby

from .gradients import Gradient, luminance
from .takumi import TakumiBackend, view


def qr_symbol(text: str, max_size: int) -> dict:
    from qrcode import QRCode
    from qrcode.constants import ERROR_CORRECT_M

    code = QRCode(error_correction=ERROR_CORRECT_M, border=4)
    code.add_data(text.encode("utf-8"), optimize=0)
    matrix = code.get_matrix()
    side = len(matrix)
    runs = []
    for y, row in enumerate(matrix):
        x = 0
        for dark, cells in groupby(row):
            width = sum(1 for _ in cells)
            if dark:
                runs.append(f"M{x} {y}h{width}v1h-{width}z")
            x += width
    return {"side": side, "pixels": side * (max_size // side), "path": "".join(runs)}


class QrBackend(TakumiBackend):
    def pages(self, renderer, model):
        body = view("tools/qr.html", code=qr_symbol(model["text"], 864))
        yield renderer.card(body, stylesheet="tools/qr.css", detail="QR Code")


class ColorBackend(TakumiBackend):
    def pages(self, renderer, model):
        color = model["hex"]
        gradient = Gradient(model["name"], (color, "#ffffff"))
        code = qr_symbol("https://gradients.app/zh/color/" + color[1:].lower(), 264)
        body = view("tools/color.html", color=model, light_ink=luminance(color) < 0.5, code=code)
        yield renderer.card(body, gradient=gradient, stylesheet="tools/color.css", detail=model["source"])


def recipe_rows(lines):
    for line in lines:
        title = line.startswith(("## ", "### ", "#### "))
        if title:
            line = line.lstrip("# ")
        elif line.startswith(("- ", "* ")):
            line = "• " + line[2:]
        line = line.replace("**", "").replace("`", "")
        for offset in range(0, len(line), 180):
            yield title, line[offset : offset + 180]


class RecipeBackend(TakumiBackend):
    def pages(self, renderer, model):
        pages = renderer.paginate(
            list(recipe_rows(model["lines"])),
            lambda rows: view("tools/recipe.html", rows=rows),
            title=model["name"],
            stylesheet="tools/recipe.css",
            detail="HowToCook",
        )
        for number, page in enumerate(pages, 1):
            if number > 6:
                raise ValueError("Too many recipe pages")
            yield page
