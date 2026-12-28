"""Extract numeric lines from one Yurisaki 1920×1750 sheet, in memory."""

import io

from PIL import Image, ImageOps, ImageStat

from . import Cell, Header, Result, SheetError, header_value, score_value

MAX_BYTES = 8 * 1024 * 1024
HEADER_BOXES = ((94, 298, 207, 317), (294, 298, 407, 317), (95, 378, 207, 397))
COLUMNS = (37, 413, 790, 1167, 1543)
DIGITS = "0123456789"
POTENTIAL = "Potential0123456789., >TLNCHFERPM"


def _read(line, recognize, allowed, parse, *, both=False):
    background = ImageStat.Stat(line).median[0]
    if sum(n for i, n in enumerate(line.histogram()) if abs(i - background) > 24) < 40:
        return None
    enlarged = line.resize((line.width * 3, line.height * 3), Image.Resampling.BICUBIC)
    best, confidence = None, -1.0
    for invert in (background < 128, background >= 128):
        text, certainty = recognize(ImageOps.invert(enlarged) if invert else enlarged, allowed)
        value = parse(text)
        if value is not None and certainty > confidence:
            best, confidence = value, certainty
            if not both:
                break
    return best


def _potential(text):
    cell = Cell.parse(text)
    return cell if cell.ptt is not None or cell.constant is not None else None


def _refine(cells, sheet, recognize):
    # Recheck against the larger score row only if the header cannot confirm the first pass.
    previous = 15.0
    for index, cell in enumerate(cells):
        if cell == Cell():
            continue
        x, y = COLUMNS[index % 5], 440 + index // 5 * 125
        crop = sheet.crop((x + 98, y + 31, x + 340, y + 53))
        score = _read(crop, recognize, DIGITS + "'", score_value)
        if score is not None:
            following = next((c.ptt for c in cells[index + 1 :] if c.ptt is not None), 0.0)
            cells[index] = cell.reconcile(score, previous, following)
        if cells[index].ptt is not None:
            previous = cells[index].ptt


def read_sheet(data: bytes, recognize) -> str:
    if not data or len(data) > MAX_BYTES:
        raise SheetError("请上传不超过 8 MiB 的成绩原图。")
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP", "BMP")) as source:
            if source.size != (1920, 1750) or getattr(source, "n_frames", 1) != 1:
                raise SheetError("请上传 1920×1750 的 Yurisaki Best50 原图，不要截屏或缩放。")
            sheet = source.convert("L")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise SheetError("无法读取成绩图，请重新上传原图。") from None

    header = Header(
        *(_read(sheet.crop(box), recognize, DIGITS + ".,", header_value, both=True) for box in HEADER_BOXES)
    )
    cells = []
    for row in range(10):
        y = 440 + row * 125
        for x in COLUMNS:
            crop = sheet.crop((x + 98, y + 61, x + 340, y + 74))
            cells.append(_read(crop, recognize, POTENTIAL, _potential) or Cell())
    result = Result.convert(cells)
    if result.problems(header) or any(c.ptt is None and c.constant is not None for c in cells):
        _refine(cells, sheet, recognize)
        result = Result.convert(cells)
    return result.report(header)
