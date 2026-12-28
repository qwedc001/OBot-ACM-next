"""Check the bundled bot, web workspace and API schema as one release."""

import json
import tomllib

from framework import __version__
from framework.paths import PROJECT_ROOT


def test_release_metadata_matches_runtime():
    for path in ("pyproject.toml", "apps/bot/pyproject.toml"):
        assert (
            tomllib.loads((PROJECT_ROOT / path).read_text(encoding="utf-8"))["project"]["version"]
            == __version__
        )
    for path in ("package.json", "apps/web/package.json", "packages/contracts/package.json"):
        assert json.loads((PROJECT_ROOT / path).read_text(encoding="utf-8"))["version"] == __version__
    schema = PROJECT_ROOT / "packages/contracts/schema/openapi.json"
    assert json.loads(schema.read_text(encoding="utf-8"))["info"]["version"] == __version__
