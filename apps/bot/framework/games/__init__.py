"""Bounded in-process sessions for turn-based chat games."""

from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic

from ..contracts import RequestContext, SceneRef, interaction_key

IDLE_SECONDS = 30 * 60


class Sessions[T]:
    def __init__(self, clock=monotonic, capacity=1024):
        self.clock, self.capacity = clock, capacity
        self._games: OrderedDict[tuple[SceneRef, str], tuple[float, T]] = OrderedDict()

    def get(self, context: RequestContext) -> T | None:
        now = self.clock()
        while self._games and next(iter(self._games.values()))[0] <= now:
            self._games.popitem(last=False)
        entry = self._games.get(interaction_key(context))
        return entry[1] if entry else None

    def save(self, context: RequestContext, game: T) -> None:
        key = interaction_key(context)
        self._games[key] = (self.clock() + IDLE_SECONDS, game)
        self._games.move_to_end(key)
        if len(self._games) > self.capacity:
            self._games.popitem(last=False)

    def end(self, context: RequestContext) -> None:
        self._games.pop(interaction_key(context), None)

    def apply(self, context: RequestContext, command: str, move, *args) -> "Turn":
        current = self.get(context)
        if current is None:
            return inactive(command)
        after, turn = move(current, *args)
        if after is None:
            self.end(context)
        elif after is not current:
            # Invalid moves do not extend the timeout or consume undo history.
            self.save(context, after)
        return turn


@dataclass(frozen=True)
class Turn:
    caption: str
    view: str = ""
    model: dict | None = None
    fallback: str = ""


def inactive(command: str) -> Turn:
    return Turn(f"没有进行中的游戏。对局闲置 30 分钟后过期，请发送 /{command} 开始。")
