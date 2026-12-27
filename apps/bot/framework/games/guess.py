"""Rules for interval guessing and distinct-digit bulls and cows."""

from dataclasses import dataclass, replace
from random import Random

from . import Turn


@dataclass(frozen=True)
class Interval:
    low: int
    high: int
    target: int
    trials: int = 0

    @classmethod
    def start(cls, rng: Random):
        low = rng.randint(1, 49900)
        high = rng.randint(low + 100, 50000)
        return cls(low, high, rng.randint(low, high))

    @property
    def bounds(self):
        return f"目标位于闭区间 [{self.low}, {self.high}] 内"

    def guess(self, number: int) -> tuple["Interval | None", Turn]:
        if not self.low <= number <= self.high:
            return self, Turn(f"数字超出当前范围，本次不计数。{self.bounds}。")
        trials = self.trials + 1
        if number == self.target:
            size = self.high - self.low + 1
            return None, Turn(
                f"恭喜你猜对了，答案是 {number}，总共猜了 {trials} 次。\n"
                f"最后一次从 {size} 个数中随机选一个，猜中的概率为 {100 / size:.2f}%。"
            )
        if number < self.target:
            game = replace(self, low=number + 1, trials=trials)
            hint = "太小了！"
        else:
            game = replace(self, high=number - 1, trials=trials)
            hint = "太大了！"
        return game, Turn(f"{hint}\n{game.bounds}，目前总共猜了 {trials} 次。")


@dataclass(frozen=True)
class Code:
    target: str
    trials: int = 0
    history: tuple[tuple[str, int, int], ...] = ()

    @classmethod
    def start(cls, rng: Random):
        first = rng.choice("123456789")
        others = rng.sample("0123456789".replace(first, ""), rng.randint(3, 5))
        return cls(first + "".join(others))

    def board(self, caption: str, *, ended: bool = False) -> Turn:
        model = {
            "length": len(self.target),
            "trials": self.trials,
            "answer": self.target if ended else "",
            "history": self.history,
        }
        lines = [
            f"{i}. {guess}  {a}A{b}B"
            for i, (guess, a, b) in enumerate(self.history, self.trials - len(self.history) + 1)
        ]
        return Turn(caption, "game.code", model, "\n".join(lines))

    def guess(self, digits: str) -> tuple["Code | None", Turn]:
        if not digits.isascii() or not digits.isdigit() or len(digits) != len(self.target):
            return self, Turn(f"请输入 {len(self.target)} 位半角数字。")
        if digits.startswith("0") or len(set(digits)) != len(digits):
            return self, Turn("首位不能为 0，且各位数字不能重复。")
        a = sum(x == y for x, y in zip(self.target, digits, strict=True))
        b = len(set(self.target) & set(digits)) - a
        # A bounded transcript keeps a long game legible and caps renderer input.
        game = replace(self, trials=self.trials + 1, history=(*self.history[-11:], (digits, a, b)))
        if digits == self.target:
            return None, game.board(f"恭喜你猜对了，答案是 {digits}，总共猜了 {game.trials} 次。", ended=True)
        return game, game.board(
            f"{digits} → {a}A{b}B，已猜 {game.trials} 次。A 表示位置正确，B 表示位置不对。"
        )
