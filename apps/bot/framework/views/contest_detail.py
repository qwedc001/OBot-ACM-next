"""The expanded contest view shares the list snapshot and card footer."""

from ..contests import Contest, format_duration, format_time
from .sections import icon
from .takumi import view

STYLE = "contests/detail.css"


def elapsed(contest, now):
    return min(1, max(0, (now - contest.start) / max(1, contest.duration)))


def contest_detail(renderer, model):
    contest = Contest(**model["items"][0])
    now = model["now"]
    fields = (
        ("开始时间 · 北京时间", format_time(contest.start)),
        ("结束时间 · 北京时间", format_time(contest.end)),
        ("当前状态", contest.status(now)),
        ("比赛时长", format_duration(contest.duration)),
    )
    body = view(
        "contests/detail.html",
        symbol=icon(contest.platform, 32),
        title=model["title"],
        contest=contest,
        fields=fields,
        running=contest.phase(now) == "running",
        percent=elapsed(contest, now) * 100,
        updated=format_time(now),
        warnings=model.get("warnings", ()),
    )
    return renderer.card(body, width=1472, stylesheet=STYLE)
