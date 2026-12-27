"""Importable render fixtures; independent of NoneBot/pytest setup."""

import io
import json
import os
import time
from pathlib import Path

from framework.clients.renderer import RenderedImage
from framework.views.takumi import TakumiBackend, template


class ProbeBackend:
    def render(self, model):
        if model.get("started"):
            Path(model["started"]).write_text(json.dumps({"pid": os.getpid(), "at": time.time()}))
        if model.get("release"):
            deadline = time.monotonic() + 30
            while not Path(model["release"]).exists():
                if time.monotonic() > deadline:
                    raise TimeoutError("Test gate was not released")
                time.sleep(0.01)
        if model.get("exit"):
            os._exit(17)
        if model.get("error"):
            raise ValueError("private-content-must-not-escape")
        assert "OBOT_TEST_SECRET" not in os.environ
        from PIL import Image

        output = io.BytesIO()
        width = model.get("width", 24)
        Image.new("RGBA", (width, 12), model.get("color", "red")).save(output, format="PNG")
        return RenderedImage(output.getvalue(), "image/png", width, 12)

    def render_pages(self, model):
        return (self.render(model), self.render({**model, "width": 36}))


class CardProbe(TakumiBackend):
    def pages(self, engine, model):
        if model.get("started"):
            Path(model["started"]).write_text(str(os.getpid()))
            time.sleep(30)
        if model.get("fail"):
            raise RuntimeError(model["fail"])
        logo = engine.image(model["logo"]) if model.get("logo") else None

        def row_body(rows):
            return template(
                """{% if logo %}<img src="{{ logo }}" width="96" height="96">{% endif %}
                   {% for row in rows %}<div style="height:{{ height }}px">{{ row }}</div>{% endfor %}""",
                logo=logo,
                rows=rows,
                height=model.get("height", 70),
            )

        yield from engine.paginate(
            model["rows"],
            row_body,
            title="渲染回归",
            width=model.get("width", 1172),
        )
