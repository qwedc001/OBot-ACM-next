"""Rating-aware profile view; native drawing stays in the render worker."""

from ..profiles import clean
from .gradients import Gradient
from .sections import icon
from .takumi import TakumiBackend, view

CF_RANKS = (
    (1200, "#808080"),
    (1400, "#008000"),
    (1600, "#03a89e"),
    (1900, "#0000ff"),
    (2100, "#aa00aa"),
    (2300, "#ff8c00"),
    (2400, "#bbbb00"),
    (float("inf"), "#ff0000"),
)
NK_RANKS = (
    (700, "#b4b4b4"),
    (1100, "#c177e7"),
    (1500, "#5ea1f4"),
    (2000, "#25bb9b"),
    (2400, "#ffd700"),
    (2800, "#ff8800"),
    (float("inf"), "#ff020a"),
)
ATC_COLORS = ("#808080", "#804000", "#008000", "#00c0c0", "#0000ff", "#c0c000", "#ff8000", "#ff0000")


def profile_accent(platform: str, rating: int | None, rank: str) -> str:
    """Exact legacy thresholds; AtCoder's badge represents the highest rank."""
    if platform == "CPCFinder":
        # CPC Rating: <400 灰, <800 绿, <1200 青, <1600 蓝, <2000 黄, <2400 橙, 2400+ 红
        r = rating or 0
        if r < 400:
            return "#808080"
        if r < 800:
            return "#008000"
        if r < 1200:
            return "#00c0c0"
        if r < 1600:
            return "#0000ff"
        if r < 2000:
            return "#c0c000"
        if r < 2400:
            return "#ff8000"
        return "#ff0000"
    if platform == "AtCoder":
        if rank == "King":
            return "#ff0000"
        parts = rank.split()
        if len(parts) == 2 and parts[0].isdigit():
            level = int(parts[0])
            if parts[1] == "Kyu" and 1 <= level <= 10:
                return ATC_COLORS[(10 - level) // 2]
            if parts[1] == "Dan" and 1 <= level <= 10:
                return ATC_COLORS[min(7, 5 + (level - 1) // 2)]
        return ATC_COLORS[min(7, max(0, rating or 0) // 400)]
    bands = CF_RANKS if platform == "Codeforces" else NK_RANKS
    return next(color for ceiling, color in bands if (rating or 0) < ceiling)


STYLE = "profile/card.css"


class ProfileBackend(TakumiBackend):
    def pages(self, renderer, model):
        platform = model["platform"]
        rank = clean(model["rank"], 64)
        rating = model["rating"]
        accent = profile_accent(platform, rating, rank).upper()
        if platform == "牛客" and rank in {"ACM", "团队"}:
            rank = next(
                label
                for (ceiling, _), label in zip(
                    NK_RANKS, ("#灰", "#紫", "#蓝", "#青", "#黄", "#橙", "#红"), strict=True
                )
                if (rating or 0) < ceiling
            )
        palette = Gradient(accent, ("#FCFCFC", accent))
        rating = str(rating) if rating is not None else "Unrated"
        rank_size = renderer.fit_size([rank], 608, 40, 28)
        pill_width = renderer.text_width(rank, rank_size) + 56
        rating_width = max(256, 1216 - 2 * 64 - pill_width - 72)
        metrics = [(clean(label, 32), clean(value, 60)) for label, value in model["metrics"][:8]]
        columns = max(1, len(metrics)) if len(metrics) <= 4 else (3 if len(metrics) % 3 == 0 else 4)
        metric_width = (1216 - 32 * (columns - 1)) // columns - 80
        sections = [
            (clean(section["title"], 32), [clean(line) for line in section["lines"][:5]])
            for section in model.get("sections", ())[:6]
        ]
        if model.get("warnings"):
            sections.append(("数据提示", [clean(line) for line in model["warnings"][:5]]))
        body = view(
            "profile/card.html",
            symbol=icon(platform, 36),
            platform="NowCoder" if platform == "牛客" else platform,
            handle=clean(model["handle"], 64),
            rating=rating,
            rank=rank,
            note=clean(model.get("rating_note", "")),
            avatar=renderer.optional_image(model.get("avatar"), max_side=352),
            social=[clean(value) for value in model["details"][:6]],
            timeline=[clean(value) for value in model.get("timeline", ())[:4]],
            metrics=metrics,
            columns=columns,
            sections=sections,
            metric_size=renderer.fit_size((value for _, value in metrics), metric_width, 56, 40),
            rating_size=renderer.fit_size([rating], rating_width, 168, 108),
            rank_size=rank_size,
        )
        yield renderer.card(body, width=1472, gradient=palette, stylesheet=STYLE)
