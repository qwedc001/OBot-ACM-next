"""Pure presentation models for public information cards."""

from .takumi import TakumiBackend, view


class AboutBackend(TakumiBackend):
    def pages(self, renderer, model):
        yield renderer.card(view("ops/about.html", **model), stylesheet="ops/about.css")


def _bar(value):
    if value is None:
        return {"tone": "missing", "height": 72}
    tone = "ok" if value >= 99 else "degraded" if value >= 95 else "down"
    return {"tone": tone, "height": 12 + round(60 * (value / 100) ** 6)}


class UptimeBackend(TakumiBackend):
    def pages(self, renderer, model):
        tones = {"正常": "ok", "异常": "down", "暂停": "degraded"}
        monitors = [
            {
                "label": monitor["label"],
                "status": monitor["status"],
                "tone": tones.get(monitor["status"], "unknown"),
                "bars": [_bar(value) for value in monitor["ratios"]],
            }
            for monitor in model["monitors"]
        ]

        def body(rows):
            return view("ops/uptime.html", rows=rows, fetched=model["fetched"], summary=model["summary"])

        yield from renderer.paginate(monitors, body, title="外部服务状态", stylesheet="ops/uptime.css")
