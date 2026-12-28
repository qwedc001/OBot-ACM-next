"""Opt-in mirror settings follow a canonical actor. Only successful passive images spend them."""

from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import dataclass

from ..clients.jobs import QueueClosed, QueueFull
from ..messages import Image, Message, Voice
from ..voice import MAX_CHARS
from .base import Service

MODES = {"l": "左侧", "r": "右侧", "t": "上方", "b": "下方"}


@dataclass
class _Mirror:
    direction: str
    remaining: int


class MediaService(Service):
    dependencies = ("clients.media",)

    @classmethod
    def build(cls, container):
        data = container.data_dir or container.settings.obot_data_dir
        return cls(container.clients.media, data / "resources/Huo-Zi-Yin-Shua")

    def __init__(self, client, voices):
        self.client, self.voices = client, voices
        self._settings = OrderedDict()

    def configure(self, actor, direction: str, count: int):
        direction = direction.lower()
        if (direction not in MODES and direction != "i") or not 1 <= count <= 999:
            return "请用 /trans i|l|r|t|b 次数，次数范围 1–999。"
        self._settings.pop(actor.id, None)
        if direction == "i":
            return "已恢复原图。"
        if len(self._settings) >= 2048:
            self._settings.popitem(last=False)
        self._settings[actor.id] = _Mirror(direction, count)
        return f"接下来由你触发的 {count} 张可镜像图片将按{MODES[direction]}对称。"

    @asynccontextmanager
    async def prepare(self, actor, message):
        plan = self._settings.get(actor.id)
        if not plan or not plan.remaining:
            yield message
            return
        reserved = 0
        try:
            parts = list(message.parts)
            for index, part in enumerate(parts):
                if not plan.remaining or self._settings.get(actor.id) is not plan:
                    break
                if not isinstance(part, Image) or not part.allow_transform or isinstance(part.source, str):
                    continue
                # Reserve before yielding to the queue. No lock covers rendering or network I/O.
                plan.remaining -= 1
                reserved += 1
                try:
                    result = await self.client.mirror(part.source, plan.direction)
                except (ValueError, ImportError, OSError, QueueClosed, QueueFull):
                    plan.remaining += 1
                    reserved -= 1
                    continue
                filename = "mirror.gif" if result.startswith(b"GIF") else "mirror.png"
                parts[index] = Image(result, filename)
            yield Message(*parts) if reserved else message
            reserved = 0
        finally:
            # A new setting is a different object. Failed old jobs cannot mutate it.
            plan.remaining += reserved

    async def speak(self, text: str):
        if not text.strip() or len(text) > MAX_CHARS:
            return f"请输入 1–{MAX_CHARS} 个字符的朗读文本。"
        try:
            return Voice(await self.client.speech(self.voices, text))
        except ImportError:
            return "语音编码组件不可用，请联系管理员安装 voice 依赖。"
        except (QueueFull, QueueClosed, TimeoutError):
            return "语音任务繁忙，请稍后重试。"
        except (ValueError, OSError):
            return "语音素材缺失、无法读取或合成超限，请缩短文本或联系管理员。"
