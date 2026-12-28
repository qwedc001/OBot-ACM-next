"""Public single-contest standings. Optional rating data cannot hide a valid result."""

import asyncio
import re

from ..clients._cache import AsyncCache
from ..clients.http import UpstreamError
from ..profiles import ProfileNotFound, clean
from .base import Service

PARTICIPATION = {
    "CONTESTANT": "正式参赛",
    "PRACTICE": "练习",
    "VIRTUAL": "虚拟参赛",
    "MANAGER": "管理比赛",
    "OUT_OF_COMPETITION": "打星参赛",
}
PHASE = {
    "BEFORE": "即将开始",
    "CODING": "正在比赛",
    "PENDING_SYSTEM_TEST": "等待重测",
    "SYSTEM_TEST": "正在重测",
    "FINISHED": "已结束",
}
BAD_DATA = (
    UpstreamError,
    TimeoutError,
    TypeError,
    ValueError,
    KeyError,
    AttributeError,
    IndexError,
    OverflowError,
)


def _format_row(row):
    party = row["party"]
    kind = party["participantType"]
    title = PARTICIPATION.get(kind, "参赛")
    if party.get("teamName"):
        title += " · " + clean(party["teamName"], 60)
    if party.get("ghost"):
        title += " (Ghost)"
    results = row["problemResults"]
    solved = sum("bestSubmissionTimeSeconds" in result for result in results)
    rejected = sum(int(result.get("rejectedAttemptCount", 0)) for result in results)
    lines = [title, f"通过 {solved} 题，失败 {rejected} 次"]
    if kind != "PRACTICE":
        lines.append(f"位次 {row['rank']}，总分 {row['points']:g}，总罚时 {row['penalty']}")
        good, bad = row.get("successfulHackCount", 0), row.get("unsuccessfulHackCount", 0)
        if good or bad:
            lines.append(f"Hack 成功 {good} 次，失败 {bad} 次")
    return "\n".join(lines)


class StandingsService(Service):
    dependencies = ("clients.codeforces", "clients.nowcoder")

    @classmethod
    def build(cls, container):
        return cls(container.clients.codeforces, container.clients.nowcoder)

    def __init__(self, cf, nk):
        self.cf, self.nk = cf, nk
        self.queries = AsyncCache(ttl=20, capacity=128, timeout=18)
        self.ratings = AsyncCache(ttl=60, capacity=4, timeout=12)

    async def close(self):
        await asyncio.gather(self.queries.close(), self.ratings.close())

    async def codeforces(self, handle, contest_id):
        if not re.fullmatch(self.cf.pattern, handle):
            return self.cf.hint
        if not re.fullmatch(r"[1-9][0-9]{0,9}", contest_id):
            return "比赛 ID 必须为正整数，例如 /cf standing tourist 2057。"

        async def fetch():
            if not await self.cf.check_user_exists(handle):
                raise ProfileNotFound
            try:
                return await self.cf.standing(int(contest_id), handle)
            except ProfileNotFound:
                return None

        try:
            result = await self.queries.get(f"cf:{contest_id}:{handle.casefold()}", fetch)
            if result is None:
                return "[Codeforces] 比赛不存在。"
            contest, rows = result
            phase = PHASE.get(contest.get("phase"), "状态未知")
            header = f"[Codeforces] {handle} · {contest_id} {clean(contest['name'])}（{phase}）"
            if not rows:
                return header + "\n未参赛或暂无榜单信息。"
            sections = [_format_row(row) for row in rows[:10]]
            if len(rows) > 10:
                sections.append("仅展示前 10 条记录。")
            if any(
                row["party"]["participantType"] == "CONTESTANT" and "teamId" not in row["party"]
                for row in rows[:10]
            ):
                sections.append(await self._rating(contest, handle))
            return header + "\n\n" + "\n\n".join(sections)
        except ProfileNotFound:
            return "[Codeforces] 用户不存在。"
        except BAD_DATA:
            return "Codeforces 比赛榜单暂时无法获取，请稍后重试。"

    async def _rating(self, contest, handle):
        try:
            field = await self.ratings.get(str(contest["id"]), lambda: self.cf.rating_field(contest))
            if field is not None:
                return await asyncio.to_thread(field.describe, handle)
        except (ProfileNotFound, *BAD_DATA):
            pass
        return "表现分与 Rating 变化暂不可用。"

    async def nowcoder(self, first, second=None, *, by_name=False):
        if len(first) > 160 or (second is not None and len(second) > 160):
            return "比赛名称或用户标识过长，请限制在 160 字内。"
        by_name = by_name or not first.isdecimal()
        if by_name and not second:
            return '请使用 /nk standing <比赛ID> [用户] 或 /nk standing <用户> "比赛名"。'
        if not by_name and not re.fullmatch(r"[1-9][0-9]{0,11}", first):
            return "比赛 ID 必须为正整数。"
        handle = first if by_name else second or ""

        async def fetch():
            cid = await self.nk.find_contest(second) if by_name else first
            if not cid:
                return "没有找到匹配的牛客比赛，请尝试比赛 ID。"
            data = await self.nk.standings(cid, search_user_name=handle)
            title = f"[NowCoder] 比赛 {cid}" + (f" 选手 {clean(handle)}" if handle else "")
            rows = data["rank_data"]
            if not rows:
                return title + ("\n未找到该选手的榜单数据。" if handle else "\n暂无榜单数据。")
            lines = [self.nk.format_standing_entry(row, data["rank_type"]) for row in rows[:10]]
            if len(rows) > 10:
                lines.append("最多展示 10 条榜单信息。")
            return title + "\n\n" + "\n\n".join(lines)

        try:
            return await self.queries.get(f"nk:{by_name}:{(first, second)!r}", fetch)
        except BAD_DATA:
            return "获取牛客比赛榜单失败，请检查比赛信息或稍后重试。"
