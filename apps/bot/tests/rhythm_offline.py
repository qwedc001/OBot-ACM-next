"""Optional CPU smoke test. Requires the locally installed EasyOCR English model."""

import argparse
import asyncio
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from framework.clients.ocr import OcrClient
from framework.rhythm.sheet import read_sheet


async def main(directory):
    sheet = Image.new("L", (1920, 1750), 255)
    draw = ImageDraw.Draw(sheet)
    small, large = ImageFont.load_default(size=12), ImageFont.load_default(size=17)
    for point in [(95, 298), (295, 298), (96, 378)]:
        draw.text(point, "12.30000", font=large, fill=0)
    for row in range(10):
        for x in (136, 512, 889, 1266, 1642):
            y = 440 + 125 * row
            draw.text((x, y + 61), "Potential 10.1 > 12.3000 PM", font=small, fill=0)
            draw.text((x, y + 31), "10'000'000", font=large, fill=0)
    data = io.BytesIO()
    sheet.save(data, format="PNG")
    reader = OcrClient(directory, enabled=True, gpu=False)
    result = await reader.read_latin_lines(lambda recognize: read_sheet(data.getvalue(), recognize))
    print(result)
    assert "50/50" in result and "现 B50 PTT 12.30000" in result and "旧 B30 PTT 12.10000" in result
    assert "校验未通过" not in result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    asyncio.run(main(parser.parse_args().model_dir))
