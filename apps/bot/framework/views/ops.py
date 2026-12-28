"""Pure presentation models for public information cards."""

from .gradients import ASSETS, Gradient
from .takumi import TakumiBackend, view

PAPER = Gradient("OBot", ("#fcfcfc", "#fcfcfc"))


class AboutBackend(TakumiBackend):
    def pages(self, renderer, model):
        body = view(
            "ops/about.html",
            **model,
            logo=renderer.image((ASSETS / "OBot_Logo.png").read_bytes(), 2048),
            chip=renderer.image((ASSETS / "Chip.png").read_bytes()),
        )
        yield renderer.card(body, width=1304, gradient=PAPER, stylesheet="ops/about.css", detail="公开指令")


def _bar(value):
    if value is None:
        return {"color": "#c7c7c7", "height": 300}
    color = "#17b45a" if value >= 99 else "#e8720c" if value >= 95 else "#d9363e"
    return {"color": color, "height": round(60 + 240 * (value / 100) ** 6, 2)}


def _heading(statuses):
    if "异常" in statuses:
        return "部分服务异常", "Some Systems Down", "#e8720c"
    if statuses == {"正常"}:
        return "所有服务均正常运行", "All Systems Operational", "#17b45a"
    return "外部服务状态", "System Status", "#c7c7c7"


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
        heading = _heading({monitor["status"] for monitor in monitors})

        def body(rows):
            return view(
                "ops/uptime.html",
                rows=rows,
                heading=heading,
                fetched=model["fetched"],
                summary=model["summary"],
            )

        yield from renderer.paginate(
            monitors, body, width=1728, gradient=PAPER, stylesheet="ops/uptime.css", detail="Uptime Robot"
        )
