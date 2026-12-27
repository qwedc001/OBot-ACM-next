"""Original text interactions with short-lived character and sleep states."""

import math
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from random import Random
from time import monotonic
from uuid import uuid4
from zoneinfo import ZoneInfo

from apscheduler.jobstores.base import JobLookupError
from nonebot.log import logger

from ..clients.reply import DeliveryFailed, ReplyClient
from ..contracts import SceneRef
from ..messages import SendTarget
from .base import Service
from .chat import interaction_key

_EFFECTS = (
    ("轻盈", "脚步轻得像踩在云上。"),
    ("夜视", "远处的路标也看得清了。"),
    ("顺风", "赶路时总有一阵微风推着你。"),
    ("花火", "走过的草地开出小花。"),
    ("瞬间清醒", "困意一扫而空。"),
)
_JOKES = ("枕头还在编译，请稍后再试。", "刚喝过咖啡，暂时睡不着。", "闹钟比你先睡着了。")
_CAMP = ("帐篷还没搭好。", "风太大了，先把篝火熄灭吧。", "营地附近还有小动物在散步。")


@dataclass
class Player:
    mode: str = "生存"
    until: float = 0
    effects: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Sleep:
    text: str
    job_id: str = ""


def _duration(seconds: float) -> str:
    minutes, seconds = divmod(max(int(seconds), 0), 60)
    return f"{minutes:02d}:{seconds:02d}"


class MCService(Service):
    dependencies = ("clients.reply",)

    @classmethod
    def build(cls, container):
        return cls(container.clients.reply)

    def __init__(self, reply: ReplyClient, *, rng=None, clock=monotonic, scheduler=None):
        self.reply, self.scheduler = reply, scheduler
        self.rng, self.clock = rng or Random(), clock
        self.players: OrderedDict[tuple[SceneRef, str], Player] = OrderedDict()
        self.sleeping: dict[tuple[SceneRef, str], str] = {}

    def _player(self, ctx):
        key = (ctx.scene, ctx.actor.identity_key)
        player = self.players.setdefault(key, Player())
        self.players.move_to_end(key)
        if len(self.players) > 2048:
            self.players.popitem(last=False)
        now = self.clock()
        if player.until <= now:
            player.mode = "生存"
        player.effects = {name: end for name, end in player.effects.items() if end > now}
        return player

    def mode(self, ctx, mode: str) -> str:
        player = self._player(ctx)
        if player.mode == mode:
            return f"[MC-Mode] 当前已在{mode}模式。"
        duration = self.rng.randint(30, 90)
        player.mode, player.until = mode, self.clock() + duration
        tip = ""
        if mode == "旁观者" and player.effects:
            tip = f"已清除 {len(player.effects)} 个效果。"
            player.effects.clear()
        return f"[MC-Mode] 已切换到{mode}模式，持续 {duration} 秒。{tip}"

    def reset(self, ctx) -> str:
        player = self._player(ctx)
        if player.mode == "旁观者":
            return "[MC-Kill] 旁观者模式不能使用此指令。"
        count = len(player.effects)
        player.effects.clear()
        if player.mode == "创造":
            story = "你把迷路的风筝送回了起点。"
        else:
            story = self.rng.choice(("你追着萤火虫跑回了起点。", "你踩到传送石，回到了营地。"))
        return f"[MC-Kill] {story}已清除 {count} 个效果。"

    def effect(self, ctx) -> str:
        player = self._player(ctx)
        if player.mode == "旁观者":
            return "[MC-Effect] 旁观者模式不能使用此指令。"
        name, detail = self.rng.choice(_EFFECTS)
        if name.startswith("瞬间"):
            return f"[MC-Effect] {name} · {detail}"
        now = self.clock()
        tip = "已延长" if name in player.effects else "已添加"
        end = min(now + 5 * 99 * 60, player.effects.get(name, now) + self.rng.randint(5, 99 * 60 - 1))
        player.effects[name] = end
        return f"[MC-Effect] {tip}状态效果\n[{name}] {_duration(end - now)}\n{detail}"

    def effect_status(self, ctx) -> str:
        player = self._player(ctx)
        if player.mode == "旁观者":
            return "[MC-Effect] 旁观者模式不能使用此指令。"
        if not player.effects:
            return "[MC-Effect] 你身上没有状态效果。"
        now = self.clock()
        lines = [f"[{name}] {_duration(end - now)}" for name, end in player.effects.items()]
        return f"[MC-Effect] 共有 {len(lines)} 个效果\n" + "\n".join(lines)

    def clear(self, ctx) -> str:
        player = self._player(ctx)
        if player.mode == "旁观者":
            return "[MC-Effect] 旁观者模式不能使用此指令。"
        count = len(player.effects)
        player.effects.clear()
        return f"[MC-Effect] 已清除 {count} 个效果。"

    def sleep(self, ctx, target: SendTarget | None, style: str | None = None) -> Sleep:
        if self._player(ctx).mode == "旁观者":
            return Sleep("[MC-Sleep] 旁观者模式不能使用此指令。")
        key = interaction_key(ctx)
        if key in self.sleeping:
            return Sleep("[MC-Sleep] O 宝睡着了，等会儿再来吧。")
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        probability = 0.12 + 0.08 * math.cos(math.tau * (now.hour * 60 + now.minute) / 1440)
        if self.rng.random() >= probability:
            reasons = {"mc": _CAMP, "joking": _JOKES}.get(style, _CAMP + _JOKES)
            return Sleep("[MC-Sleep] " + self.rng.choice(reasons))
        if target is None or len(self.sleeping) >= 256:
            return Sleep("[MC-Sleep] 晚安。")
        # Reserve synchronously, before the initial delivery yields the loop.
        job_id = "mc.wake." + uuid4().hex
        self.sleeping[key] = job_id
        return Sleep("[MC-Sleep] 晚安。", job_id)

    def schedule_wake(self, key, job_id: str, target: SendTarget | None):
        """Start the delay only after the goodnight message reached its scene."""
        if not job_id or self.sleeping.get(key) != job_id or target is None:
            return
        try:
            if self.scheduler is None:
                from nonebot_plugin_apscheduler import scheduler

                self.scheduler = scheduler
            delay = self.rng.randint(30, 120)
            self.scheduler.add_job(
                self._wake,
                "date",
                run_date=datetime.now(ZoneInfo("Asia/Shanghai")) + timedelta(seconds=delay),
                id=job_id,
                args=(key, job_id, target, self.clock() + delay),
                misfire_grace_time=None,
            )
        except Exception as error:
            self.sleeping.pop(key, None)
            logger.warning("MC wake-up scheduling unavailable: {}", type(error).__name__)

    async def _wake(self, key, job_id: str, target: SendTarget, due: float):
        if self.sleeping.get(key) != job_id:
            return
        self.sleeping.pop(key)
        if self.clock() > due + 10:
            return
        try:
            await self.reply.send_to("[MC-Sleep] 早上好。", target)
        except (DeliveryFailed, ValueError, NotImplementedError):
            logger.warning("MC wake-up delivery unavailable")

    def cancel(self, key, job_id: str):
        if job_id and self.sleeping.get(key) == job_id:
            self.sleeping.pop(key)
            if self.scheduler is None:
                return
            try:
                self.scheduler.remove_job(job_id)
            except JobLookupError:
                pass

    async def close(self):
        for key, job_id in list(self.sleeping.items()):
            self.cancel(key, job_id)
        self.players.clear()
