"""Update each turn synchronously, then render its public snapshot in a worker."""

from asyncio import Lock
from random import Random
from time import monotonic
from weakref import WeakValueDictionary

from ..clients.artifacts import ArtifactUnavailable
from ..clients.jobs import QueueClosed, QueueFull
from ..clients.renderer import RenderClient
from ..contracts import RequestContext, interaction_key
from ..games import Sessions, Turn, inactive
from ..games.garden import Garden
from ..games.guess import Code, Interval
from ..messages import Image, Message
from ..views.games import CodeBackend, GardenBackend
from .base import Service


class GamesService(Service):
    dependencies = ("clients.renderer",)

    @classmethod
    def build(cls, container):
        return cls(container.clients.renderer)

    def __init__(self, renderer: RenderClient, *, clock=monotonic, rng: Random | None = None):
        self.renderer, self.rng = renderer, rng or Random()
        renderer.register("game.code", CodeBackend())
        renderer.register("game.garden", GardenBackend())
        self.intervals = Sessions[Interval](clock)
        self.codes = Sessions[Code](clock)
        self.gardens = Sessions[Garden](clock)
        self._locks = WeakValueDictionary()

    def delivery(self, context: RequestContext, game: str) -> Lock:
        # Serialize all replies in a game, including errors and text-only turns. No lock survives
        # the last waiter; cancellation of a renderer releases it normally.
        return self._locks.setdefault((interaction_key(context), game), Lock())

    async def present(self, context: RequestContext, turn: Turn, *, images: bool) -> str | Message:
        if not turn.model:
            return turn.caption
        if images:
            try:
                artifact = await self.renderer.render(context.actor, turn.view, turn.model)
                image = await self.renderer.artifacts.read(context.actor, artifact.id)
                return Message(turn.caption, Image(image))
            except (
                ImportError,
                OSError,
                ValueError,
                TimeoutError,
                QueueClosed,
                QueueFull,
                ArtifactUnavailable,
            ):
                pass
        return "\n".join(filter(None, (turn.caption, turn.fallback)))

    def start_interval(self, ctx):
        current = self.intervals.get(ctx)
        if current:
            return Turn(f"游戏已经开始，{current.bounds}。发送 /guess 数字 继续。")
        game = Interval.start(self.rng)
        self.intervals.save(ctx, game)
        return Turn(f"区间猜数字开始！{game.bounds}。发送 /guess 数字 猜测，/guess stop 结束。")

    def guess_interval(self, ctx, number: int):
        return self.intervals.apply(ctx, "guess", Interval.guess, number)

    def stop_interval(self, ctx):
        game = self.intervals.get(ctx)
        if not game:
            return inactive("guess")
        self.intervals.end(ctx)
        return Turn(f"游戏终止，答案是 {game.target}，总共猜了 {game.trials} 次。")

    def start_code(self, ctx):
        game = self.codes.get(ctx)
        if game:
            return game.board(f"游戏已经开始，目标为 {len(game.target)} 位数。")
        game = Code.start(self.rng)
        self.codes.save(ctx, game)
        return game.board(
            f"1A2B 开始！目标为 {len(game.target)} 位数，各位不同，首位非零。发送 /1a2b 数字 猜测。"
        )

    def guess_code(self, ctx, digits: str):
        return self.codes.apply(ctx, "1a2b", Code.guess, digits)

    def stop_code(self, ctx):
        game = self.codes.get(ctx)
        if not game:
            return inactive("1a2b")
        self.codes.end(ctx)
        return game.board(f"游戏终止，答案是 {game.target}，总共猜了 {game.trials} 次。", ended=True)

    def start_garden(self, ctx, width: int = 24):
        game = self.gardens.get(ctx)
        if game:
            return game.board("游戏已经开始，请继续种植。")
        if not 16 <= width <= 24:
            return Turn("花圃宽度应为 16–24 列。")
        game = Garden.start(width, self.rng)
        self.gardens.save(ctx, game)
        return game.board("方块花圃开始！填满任意 2×2 方格即可收获。")

    def show_garden(self, ctx):
        game = self.gardens.get(ctx)
        return game.board("当前花圃") if game else inactive("tt")

    def plant(self, ctx, turns: int, column: int):
        return self.gardens.apply(ctx, "tt", Garden.plant, turns, column, self.rng)

    def undo(self, ctx):
        return self.gardens.apply(ctx, "tt", Garden.undo)

    def stop_garden(self, ctx):
        game = self.gardens.get(ctx)
        if not game:
            return inactive("tt")
        self.gardens.end(ctx)
        return game.board("游戏结束。", ended=True)
