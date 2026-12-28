"""Local score-sheet OCR and optional read-only release metadata."""

import asyncio

from nonebot.log import logger

from ..clients.http import UpstreamError
from ..clients.jobs import QueueClosed, QueueFull
from ..rhythm import SheetError, score_bonus
from ..rhythm.sheet import MAX_BYTES, read_sheet
from .base import Service


class RhythmService(Service):
    dependencies = ("clients.http", "clients.jobs", "clients.ocr", "clients.arc_version")

    @classmethod
    def build(cls, container):
        clients = container.clients
        return cls(clients.http, clients.jobs, clients.ocr, clients.arc_version)

    def __init__(self, http, jobs, ocr, versions):
        self.http, self.jobs, self.ocr, self.versions = http, jobs, ocr, versions

    def check(self, attachments: tuple[str, ...]) -> str | None:
        if not attachments:
            return (
                "[六字游戏] 未找到可下载的同场景图片。请将 1920×1750 的 Yurisaki Best50 原图"
                "和 /arcb50 一起发送。引用缺少地址或无法核实来源时，请重新附图。"
            )
        if not self.ocr.enabled:
            return "[六字游戏] 本机未启用 OCR，请联系管理员。可用 /arcb50 score 计算单曲。"
        return None

    async def recognize(self, url: str) -> str:
        async def scan():
            try:
                data = await self.http.download(url, limit=MAX_BYTES)
            except (ValueError, UpstreamError):
                raise SheetError("成绩图下载失败或超过 8 MiB，请重新附图。") from None
            return await self.ocr.read_latin_lines(lambda recognize: read_sheet(data, recognize))

        try:
            async with asyncio.timeout(self.jobs.timeout):
                future = await self.jobs.submit("rhythm:best50", scan, key="ocr")
                return await future
        except SheetError as error:
            return f"[六字游戏] {error}"
        except (QueueClosed, QueueFull, TimeoutError):
            return "[六字游戏] 识别队列繁忙或超时，请稍后再试。"
        except (ImportError, FileNotFoundError):
            return "[六字游戏] 本机缺少 OCR 依赖或英文模型，请联系管理员。"
        except Exception as error:
            logger.warning("Best50 OCR unavailable: {}", type(error).__name__)
            return "[六字游戏] 成绩识别失败，请稍后再试。"

    @staticmethod
    def single(constant: float, score: int, clear: str) -> str:
        if not 0 < constant <= 13 or not 0 <= score <= 11_000_000:
            return "[六字游戏] 定数须大于 0 且不超过 13，分数须在 0 至 11000000 之间。"
        value = max(0, constant + score_bonus(score, clear.upper()))
        return f"[六字游戏] 单曲 Potential {value:.4f}"

    async def version(self) -> str:
        try:
            version = await self.versions.version()
        except UpstreamError:
            return "[六字游戏] 版本信息暂时不可用，请稍后再试。"
        if version is None:
            return "[六字游戏] 暂未配置可信版本来源，请联系管理员。"
        return f"[六字游戏] C 版版本号 v{version}"
