"""Addressed small talk and bounded, group-local repeat detection."""

import asyncio
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from functools import cache
from random import Random
from time import monotonic

from ..contracts import SceneKind, SceneRef
from ..messages import Message, Text
from .base import Service

# Keep keyword matches separate from command routing, with short original replies.
_KEYWORDS = (
    (("谢谢", "thank", "tku"), ("不用谢！", "下次见。")),
    (("你是谁", "你谁"), ("我是 O 宝。",)),
    (("干嘛", "干什么"), ("在想今天刷哪道题。",)),
    (("猫",), ("喵",)),
    (("准备", "ready"), ("准备好了！",)),
    (("学我说话",), ("这次换你先说。",)),
    (("在哪",), ("在这里。",)),
    (("你喜欢我", "我喜欢你", "我爱你", "你爱我"), ("喜欢一起刷题的日子。",)),
    (("qaq", "qwq"), ("qwq",)),
    (("何意味",), ("有点意思。",)),
    (("你好", "掐楼", "ciallo"), ("你好呀。",)),
)
_DEFAULT = ("怎么啦？", "我在。", "有什么事吗？")
MAX_TEXT = 256


def _phonetic(text: str) -> str:
    try:
        from pypinyin import lazy_pinyin
    except ImportError:
        return text
    return "".join(lazy_pinyin(text))


@cache
def _patterns():
    return tuple((tuple(map(_phonetic, words)), replies) for words, replies in _KEYWORDS)


def _match(text: str) -> tuple[str, ...]:
    if not text:
        return _DEFAULT
    normalized = _phonetic(text.casefold())
    for patterns, replies in _patterns():
        if any(pattern in normalized for pattern in patterns):
            return replies
    return _DEFAULT


@dataclass
class _Room:
    seen: float
    addressed: float = 0
    broken: float = 0
    mimic: float = 0
    replies: deque = field(default_factory=lambda: deque(maxlen=16))
    chain: deque = field(default_factory=lambda: deque(maxlen=24))
    answered: deque = field(default_factory=lambda: deque(maxlen=32))

    def claimed(self, event_id: str) -> bool:
        return bool(event_id) and any(saved == event_id for _, saved in self.answered)

    def claim(self, event_id: str) -> None:
        # Reserve before awaiting the sender. A failed post may have reached the platform.
        if event_id:
            self.answered.append((self.seen, event_id))


class ChatService(Service):
    @classmethod
    def build(cls, container):
        return cls(
            threshold=container.settings.obot_repeat_threshold,
            excluded=container.settings.obot_repeat_excluded_scenes,
        )

    def __init__(self, *, threshold=3, excluded=frozenset(), clock=monotonic, rng=None):
        self.threshold, self.excluded = threshold, excluded
        self.clock, self.rng = clock, rng or Random()
        self._rooms: OrderedDict[tuple[SceneRef, str], _Room] = OrderedDict()

    def _room(self, key: tuple[SceneRef, str], now: float) -> _Room:
        while self._rooms and next(iter(self._rooms.values())).seen <= now - 300:
            self._rooms.popitem(last=False)
        room = self._rooms.setdefault(key, _Room(now))
        room.seen = now
        self._rooms.move_to_end(key)
        if len(self._rooms) > 1024:
            self._rooms.popitem(last=False)
        while room.replies and room.replies[0][0] <= now - 300:
            room.replies.popleft()
        while room.chain and room.chain[0][0] <= now - 60:
            room.chain.popleft()
        while room.answered and room.answered[0][0] <= now - 120:
            room.answered.popleft()
        return room

    def allow_addressed(self, key: tuple[SceneRef, str], event_id: str = "") -> bool:
        now = self.clock()
        room = self._room(key, now)
        if room.addressed > now or room.claimed(event_id):
            return False
        room.claim(event_id)
        room.addressed = now + 10
        return True

    async def keyword(self, text: str) -> str:
        return self.rng.choice(await asyncio.to_thread(_match, text[:MAX_TEXT]))

    def remember(self, scene: SceneRef, message: Message) -> None:
        """Remember only process-salted fingerprints of delivered group text."""
        if scene.kind != SceneKind.GROUP or scene.key in self.excluded:
            return
        plain = "".join(part.content for part in message.parts if isinstance(part, Text))
        text = " ".join(plain.split())
        if 2 <= len(text) <= MAX_TEXT:
            now = self.clock()
            self._room((scene, ""), now).replies.append((now, hash(text)))

    def repeat(self, scene: SceneRef, author: str, text: str, event_id: str = "") -> str | None:
        if scene.kind != SceneKind.GROUP or scene.key in self.excluded or len(text) > MAX_TEXT:
            return None
        text = " ".join(text.split())
        if not text or not author:
            return None
        now, digest = self.clock(), hash(text)
        room = self._room((scene, ""), now)
        if room.claimed(event_id):
            return None
        if any(previous == digest for _, previous in room.replies):
            room.chain.clear()
            if room.mimic <= now:
                room.claim(event_id)
                room.mimic = now + 60
                return self.rng.choice(("刚才那句是我说的呀。", "这回轮到你学我了？"))
            return None
        if room.chain and room.chain[-1][2] != digest:
            room.chain.clear()
        room.chain.append((now, hash(author), digest))
        if (
            room.broken <= now
            and len(room.chain) >= self.threshold
            and len({entry[1] for entry in room.chain}) >= 2
        ):
            room.chain.clear()
            room.claim(event_id)
            room.broken = now + 30
            return self.rng.choice(("打断一下。", "这一句已经听过啦。"))
        return None
