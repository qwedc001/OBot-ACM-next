"""Regenerate the documented public examples outside the test interpreter."""

import json
import subprocess
import sys
from pathlib import Path

from PIL import Image


def test_synthetic_cards_keep_expected_text_and_geometry(tmp_path):
    script = Path(__file__).with_name("render_samples.py")
    baseline = script.parents[3] / "docs/rendering"
    subprocess.run([sys.executable, str(script), str(tmp_path)], check=True, timeout=45)
    expected = json.loads((baseline / "samples.json").read_text(encoding="utf-8"))
    actual = json.loads((tmp_path / "samples.json").read_text(encoding="utf-8"))
    assert expected.keys() == actual.keys() and len(expected) == 11
    for name, reference in expected.items():
        sample = actual[name]
        assert sample["text"] == reference["text"]
        assert sample["width"] == reference["width"]
        assert abs(sample["height"] - reference["height"]) <= 1
        for directory, report in ((baseline, reference), (tmp_path, sample)):
            with Image.open(directory / f"{name}.png") as image:
                assert image.size == (report["width"], report["height"])
                image.verify()
