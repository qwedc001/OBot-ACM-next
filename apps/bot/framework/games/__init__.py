"""Bounded in-process sessions for turn-based chat games."""

from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic

from ..contracts import RequestContext, SceneKind, SceneRef

IDLE_SECONDS = 30 * 60


def scene_key(context: RequestContext) -> tuple[SceneRef, str]:
    # A direct-message scene can stand for a whole guild on some platforms.
    shared = context.scene.kind in {SceneKind.GROUP, SceneKind.CHANNEL}
    return context.scene, "" if shared else context.actor.identity_key


class Sessions[T]:
    def __init__(self, clock=monotonic, capacity=1024):
        self.clock, self.capacity = clock, capacity
        self._games: OrderedDict[tuple[SceneRef, str], tuple[float, T]] = OrderedDict()

    def get(self, context: RequestContext) -> T | None:
        now = self.clock()
        while self._games and next(iter(self._games.values()))[0] <= now:
            self._games.popitem(last=False)
        entry = self._games.get(scene_key(context))
        return entry[1] if entry else None

    def save(self, context: RequestContext, game: T) -> None:
        key = scene_key(context)
        self._games[key] = (self.clock() + IDLE_SECONDS, game)
        self._games.move_to_end(key)
        if len(self._games) > self.capacity:
            self._games.popitem(last=False)

    def end(self, context: RequestContext) -> None:
        self._games.pop(scene_key(context), None)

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
