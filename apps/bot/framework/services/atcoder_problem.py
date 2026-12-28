"""Shared AtCoder selection for the profile and random command families."""

from ..clients.atcoder import CONTEST_TYPES, AtcoderClient
from ..clients.http import UpstreamError
from .base import Service

INVALID = "比赛类型或难度格式有误，支持 " + "、".join(CONTEST_TYPES) + "。"


class AtcoderProblemService(Service):
    dependencies = ("clients.atcoder",)

    @classmethod
    def build(cls, container):
        return cls(container.clients.atcoder)

    def __init__(self, client: AtcoderClient):
        self.client = client

    async def pick(self, first: str | None = None, second: str | None = None, *, require_type=False) -> str:
        text, _ = await self.pick_link(first, second, require_type=require_type)
        return text

    async def pick_link(
        self, first: str | None = None, second: str | None = None, *, require_type=False
    ) -> tuple[str, str | None]:
        """Keep the selected URL separate from untrusted problem titles."""
        if first and first.lower() in CONTEST_TYPES:
            series, difficulty = first.lower(), second
        elif second and second.lower() in CONTEST_TYPES:
            series, difficulty = second.lower(), first
        elif require_type or second:
            return INVALID, None
        else:
            series, difficulty = None, first
        try:
            problem = await self.client.pick_problem(series, difficulty)
        except ValueError:
            return INVALID, None
        except (UpstreamError, TimeoutError):
            return "获取 AtCoder 题库数据失败，请稍后重试。", None
        if not problem:
            return "未找到满足条件的题目，请尝试放宽条件。", None
        index, title = problem["index"], problem["title"]
        if index and not title.lower().startswith(f"{index.lower()}."):
            title = f"{index}. {title}"
        diff = "未评定" if problem["difficulty"] is None else f"*{problem['difficulty']}"
        text = (
            f"[AtCoder] 随机选题\n\n{title}\n比赛: {problem['contest_id'].upper()}"
            f"\n难度: {diff}\n链接: {problem['url']}"
        )
        return text, problem["url"]
