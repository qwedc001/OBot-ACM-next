"""Phase-ordered contest lists, with elapsed time measured at the snapshot timestamp."""

from dataclasses import dataclass
from datetime import datetime

from ..contests import PHASES, TIMEZONE, Contest, format_duration
from .contest_detail import contest_detail, elapsed
from .layout import CardLayout, split_columns
from .sections import heading, icon
from .takumi import TakumiBackend, view

TIPS = "数据源于平台数据爬取/API调用/手动填写，仅供参考"
LABELS = {
    "running": ("Running", "RUNNING 正在进行"),
    "upcoming": ("Pending", "PENDING 即将进行"),
    "ended": ("Ended", "ENDED 已结束"),
}
STYLE = "contests/list.css"
COLUMN_BREAKS = (6, 13)


@dataclass(frozen=True)
class Entry:
    phase: str
    key: str
    body: str
    height: int


def _time(contest, now):
    start = datetime.fromtimestamp(contest.start, TIMEZONE)
    weekday = "一二三四五六日"[start.weekday()]
    status = contest.status(now)
    if now < contest.start:
        seconds = int(contest.start - now)
        for size, unit in (
            (365 * 86400, "年"),
            (30 * 86400, "个月"),
            (7 * 86400, "周"),
            (86400, "天"),
            (3600, "小时"),
            (60, "分钟"),
            (1, "秒"),
        ):
            count = seconds // size
            if count >= (2 if unit == "周" else 1):
                status = f"{count}{unit}后"
                break
    return f"{status}, {start:%y/%m/%d} 周{weekday} {start:%H:%M:%S}"


def item_markup(contest, now, index):
    return view(
        "contests/entry.html",
        index=f"{index:02}",
        contest=contest,
        running=contest.phase(now) == "running",
        ratio=elapsed(contest, now) * 100,
        platform_icon=icon(contest.platform, 20),
        platform="NOWCODER" if contest.platform == "牛客" else contest.platform.upper(),
        clock=icon("Time", 32),
        time=_time(contest, now),
        info=icon("Info", 32),
        duration=format_duration(contest.duration),
    )


def entries(renderer, model):
    now = model["now"]
    grouped = {phase: [] for phase in PHASES}
    for row in model["items"]:
        contest = Contest(**row)
        grouped[contest.phase(now)].append(contest)
    rows = [
        (phase, contest.key, item_markup(contest, now, i))
        for phase, group in grouped.items()
        for i, contest in enumerate(group, 1)
    ]
    heights = renderer.measure_blocks([item[2] for item in rows], width=CardLayout.column, stylesheet=STYLE)
    return [Entry(*row, height) for row, height in zip(rows, heights, strict=True)]


def layout_breaks(rows):
    """A new phase may begin mid-page, so count its entries independently."""
    counts = dict.fromkeys(PHASES, 0)
    longest = 0
    for size, row in enumerate(rows, 1):
        counts[row.phase] += 1
        if counts[row.phase] > longest:
            longest = counts[row.phase]
            if longest in COLUMN_BREAKS:
                yield size


def prepare_list(renderer, model, rows):
    groups = {phase: [row for row in rows if row.phase == phase] for phase in PHASES}
    longest = max(map(len, groups.values()))
    count = 1 + sum(longest >= size for size in COLUMN_BREAKS)
    sections = [
        (
            icon(LABELS[phase][0], 50),
            LABELS[phase][1],
            split_columns(group, count, lambda r: r.height, CardLayout.section_gap),
        )
        for phase, group in groups.items()
        if group
    ]
    body = view(
        "contests/list.html",
        sections=sections,
        warnings=model.get("warnings", ()),
    )
    return renderer.prepare(
        body,
        title=heading("Contest", model["title"], "Recent Competitive Programming Competitions"),
        width=CardLayout.width(count),
        tips=TIPS,
        stylesheet=STYLE,
    )


class ContestBackend(TakumiBackend):
    def pages(self, renderer, model):
        if model.get("detail"):
            yield contest_detail(renderer, model)
            return
        rows = entries(renderer, model)
        if not rows:
            yield renderer.draw(prepare_list(renderer, model, []))
            return
        yield from renderer.flow(
            rows, lambda chunk: prepare_list(renderer, model, chunk), layout_breaks=layout_breaks
        )
