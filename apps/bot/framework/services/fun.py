"""Small, local random draws and chat formatting for shared problem pickers."""

import asyncio
import json
import re
from pathlib import Path
from random import Random

from ..clients.atcoder import AtcoderClient
from ..clients.http import UpstreamError
from ..paths import PROJECT_ROOT
from .base import Service

ANSWERS = PROJECT_ROOT / "third-party/obot-dazs/dazs_ans.json"
MAX_TEXT = 500
MAX_INTEGER = 1_000_000_000


def _answers(path: Path) -> list[str]:
    with path.open("rb") as source:
        data = source.read(256 * 1024 + 1)
    if len(data) > 256 * 1024:
        raise ValueError("Oversized answer book")
    answers = json.loads(data.decode("utf-8"))
    if (
        not isinstance(answers, list)
        or not answers
        or not all(
            isinstance(answer, str) and answer.strip() and len(answer) <= MAX_TEXT for answer in answers
        )
    ):
        raise ValueError("Invalid answer book")
    return answers


class FunService(Service):
    dependencies = ("clients.atcoder",)

    @classmethod
    def build(cls, container):
        return cls(container.clients.atcoder)

    def __init__(self, atcoder: AtcoderClient, *, rng: Random | None = None, answers: Path = ANSWERS):
        self.atcoder = atcoder
        self.rng = rng or Random()
        self.answers = answers

    async def choose(self, options: str) -> str:
        if len(options) > MAX_TEXT:
            return f"选项总长度请控制在 {MAX_TEXT} 个字符以内。"
        choices = re.split("还是|[,，]", options)
        if len(choices) < 2 or not all(option.strip() for option in choices):
            return "请用“还是”或逗号分隔至少两个非空选项。"
        return f"[Random Choose]\n\n我觉得第{self.rng.randint(1, len(choices))}个更好"

    async def shuffle(self, content: str) -> str:
        if not content.strip() or len(content) > MAX_TEXT:
            return f"请输入非空文本，最多 {MAX_TEXT} 个字符。"
        characters = list(content)
        self.rng.shuffle(characters)
        return "[Random Shuffle]\n\n" + "".join(characters)

    async def integer(self, first: int, second: int) -> str:
        if max(abs(first), abs(second)) > MAX_INTEGER:
            return "参数过大，请输入 [-1e9, 1e9] 内的整数。"
        number = self.rng.randint(min(first, second), max(first, second))
        separator = "\n\n" if number >= 10_000 else " "
        return f"[Rand Number]{separator}{number}"

    async def sequence(self, size: int) -> str:
        if not 1 <= size <= 500:
            return "请输入 [1, 500] 内的整数。"
        numbers = list(range(1, size + 1))
        self.rng.shuffle(numbers)
        # Keep each item intact when text_chunks paginates long sequences.
        rows = [", ".join(map(str, numbers[i : i + 250])) for i in range(0, size, 250)]
        return "[Rand Sequence]\n\n[" + ",\n".join(rows) + "]"

    async def answer(self, question: str = "") -> str:
        if not question.strip():
            return "[答案之书] <empty>"
        if len(question) > MAX_TEXT:
            return f"问题请控制在 {MAX_TEXT} 个字符以内。"
        try:
            answers = await asyncio.to_thread(_answers, self.answers)
        except FileNotFoundError:
            return "[答案之书] 资源缺失，请联系管理员初始化答案之书子模块。"
        except (OSError, ValueError, RecursionError):
            return "[答案之书] 资源无法读取，请联系管理员检查答案文件。"
        return f"[答案之书] {self.rng.choice(answers)}"

    async def atcoder_problem(self, contest_type: str, difficulty: str | None = None) -> str:
        try:
            problem = await self.atcoder.pick_problem(contest_type, difficulty)
        except ValueError:
            return "比赛类型或难度格式有误，请查看 /help rand。"
        except (UpstreamError, TimeoutError):
            return "获取 AtCoder 题库数据失败，请稍后重试。"
        if not problem:
            return "未找到满足条件的题目，请尝试放宽条件。"
        index, title = problem["index"], problem["title"]
        if index and not title.lower().startswith(f"{index.lower()}."):
            title = f"{index}. {title}"
        diff = "未评定" if problem["difficulty"] is None else f"*{problem['difficulty']}"
        return (
            f"[AtCoder] 随机选题\n\n{title}\n比赛: {problem['contest_id'].upper()}"
            f"\n难度: {diff}\n链接: {problem['url']}"
        )
