"""Run against both wheels built from the same source tree; never import a dev install."""

import sys
from pathlib import Path
from zipfile import ZipFile


def verify(wheel: Path):
    root = Path(__file__).resolve().parents[1]
    views = root / "framework/views"
    fonts = views / "assets/na1co-sans"
    resources = [
        *(views / "templates").rglob("*.html"),
        *(views / "templates").rglob("*.css"),
        *(views / "assets").glob("*.png"),
        views / "assets/ui-gradient.json",
        views / "assets/GRADIENTS-LICENSE.txt",
        fonts / "OFL.txt",
        *(fonts / "ttf" / f"Na1coSans-{face}.ttf" for face in ("Medium", "Bold", "Black")),
    ]
    with ZipFile(wheel) as archive:
        for file in resources:
            name = file.relative_to(root).as_posix()
            assert archive.read(name) == file.read_bytes(), name
        assert len([name for name in archive.namelist() if name.endswith(".ttf")]) == 3
    print(f"{wheel.name}: {len(resources)} resources verified")


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("Pass the paths of the workspace and bot wheels")
    for filename in sys.argv[1:]:
        verify(Path(filename))
