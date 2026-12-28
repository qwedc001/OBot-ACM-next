"""One private media operation. Run in a clean interpreter, never start the Bot."""

import json
import sys
from pathlib import Path

from ..views.layout import MAX_PIXELS, fits


def _mirror(frame, direction):
    from PIL import Image

    w, h = frame.size
    # Keep the centre pixel on odd axes. Transpose only the half being copied.
    if direction in ("l", "r"):
        source, offset = (0, w - w // 2) if direction == "l" else (w - w // 2, 0)
        half = frame.crop((source, 0, source + w // 2, h))
        frame.paste(half.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (offset, 0))
    elif direction in ("t", "b"):
        source, offset = (0, h - h // 2) if direction == "t" else (h - h // 2, 0)
        half = frame.crop((0, source, w, source + h // 2))
        frame.paste(half.transpose(Image.Transpose.FLIP_TOP_BOTTOM), (0, offset))
    else:
        raise ValueError("Unknown mirror axis")
    return frame


def mirror(source, destination, direction):
    from PIL import Image, ImageSequence

    frames, durations = [], []
    with Image.open(source, formats=("PNG", "JPEG", "GIF", "WEBP")) as original:
        if not fits(*original.size):
            raise ValueError("Image exceeds dimensions")
        loop = original.info.get("loop")
        pixels = 0
        # APNG can carry a static poster outside its animation timeline.
        poster = original.format == "PNG" and original.info.get("default_image", False)
        for index, frame in enumerate(ImageSequence.Iterator(original)):
            if poster and index == 0:
                continue
            pixels += frame.width * frame.height
            if len(frames) >= 96 or pixels > MAX_PIXELS or frame.size != original.size:
                raise ValueError("Animation exceeds frame budget")
            copy = frame.convert("RGBA")
            copy.info.clear()
            frames.append(_mirror(copy, direction))
            durations.append(frame.info.get("duration", 100))
    if len(frames) == 1:
        frames[0].save(destination, format="PNG")
    else:
        frames[0].save(
            destination,
            format="GIF",
            save_all=True,
            append_images=frames[1:],
            duration=durations,
            disposal=2,
            **({"loop": loop} if loop is not None else {}),
        )


def main(kind):
    options = json.loads(Path("options.json").read_text(encoding="utf-8"))
    if kind == "mirror":
        mirror(Path("source"), Path("result"), options["direction"])
    elif kind == "speech":
        from ..voice import synthesize

        synthesize(Path(options["root"]), options["text"], Path.cwd())
    else:
        raise ValueError("Unknown media job")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except ImportError:
        sys.exit(2)
