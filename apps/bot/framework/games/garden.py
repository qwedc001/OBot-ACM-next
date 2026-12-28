"""方块花圃. Stamp a shape into the lowest available gap and harvest 2×2 plots."""

from dataclasses import dataclass, replace
from random import Random

from . import Turn

HEIGHT = 12
SHAPES = (
    ("嫩芽", ("##",)),
    ("风铃", ("#.", "##")),
    ("花心", (".#.", "###", ".#.")),
    ("花篮", ("#.#", "###")),
    ("藤蔓", ("##.", ".##", "..#")),
    ("花蕾", ("##", "##", "#.")),
)


def rotate(shape: tuple[str, ...], turns: int) -> tuple[str, ...]:
    for _ in range(turns % 4):
        shape = tuple("".join(column) for column in zip(*reversed(shape), strict=True))
    return shape


type Field = tuple[tuple[int, ...], ...]


def stamp(field: Field, piece: int, turns: int, column: int) -> Field | None:
    """Find the deepest fit, including interior gaps. Columns start at one."""
    shape = rotate(SHAPES[piece][1], turns)
    if column < 1 or column - 1 + len(shape[0]) > len(field[0]):
        return None
    cells = [(r, c + column - 1) for r, row in enumerate(shape) for c, ch in enumerate(row) if ch == "#"]
    for top in range(len(field) - len(shape), -1, -1):
        if all(field[top + r][c] == 0 for r, c in cells):
            rows = list(map(list, field))
            for r, c in cells:
                rows[top + r][c] = piece + 1
            return tuple(map(tuple, rows))
    return None


def harvest(field: Field) -> tuple[Field, int]:
    # Resolve every completed plot from the same snapshot, including overlaps.
    patches = [
        (r, c)
        for r in range(len(field) - 1)
        for c in range(len(field[0]) - 1)
        if field[r][c] and field[r][c + 1] and field[r + 1][c] and field[r + 1][c + 1]
    ]
    if not patches:
        return field, 0
    rows = list(map(list, field))
    for r, c in patches:
        rows[r][c : c + 2] = rows[r + 1][c : c + 2] = [0, 0]
    return tuple(map(tuple, rows)), len(patches)


@dataclass(frozen=True)
class Garden:
    field: Field
    piece: int
    score: int = 0
    moves: int = 0
    previous: "Garden | None" = None

    @classmethod
    def start(cls, width: int, rng: Random):
        return cls(((0,) * width,) * HEIGHT, rng.randrange(len(SHAPES)))

    def playable(self) -> bool:
        return any(
            stamp(self.field, self.piece, turns, col) is not None
            for turns in range(4)
            for col in range(1, len(self.field[0]) + 1)
        )

    def board(self, caption: str, *, ended: bool = False) -> Turn:
        name, shape = SHAPES[self.piece]
        width = len(self.field[0])
        next_piece = () if ended else shape
        model = {
            "field": self.field,
            "piece": next_piece,
            "name": name,
            "moves": self.moves,
            "score": self.score,
            "can_undo": bool(self.previous and not ended),
        }
        caption += f"\n第 {self.moves} 步 · {self.score} 分"
        lines = ["".join(str(i % 10) for i in range(1, width + 1))]
        lines.extend("".join("#" if cell else "." for cell in row) for row in self.field)
        if not ended:
            caption += f"\n待种植「{name}」。发送 /tt 旋转次数 起始列（1–{width}）。"
            lines.extend(["待种植", *shape])
        return Turn(caption, "game.garden", model, "\n".join(lines))

    def undo(self) -> tuple["Garden", Turn]:
        if self.previous is None:
            return self, Turn("没有可撤销的落子，不能连续撤销。")
        game = replace(self.previous, score=self.previous.score - 5)
        return game, game.board("已撤销上一步，扣除 5 分。")

    def plant(self, turns: int, column: int, rng: Random) -> tuple["Garden | None", Turn]:
        if not 0 <= turns <= 99 or not 1 <= column <= len(self.field[0]):
            return self, Turn(f"旋转次数为 0–99，起始列为 1–{len(self.field[0])}。")
        field = stamp(self.field, self.piece, turns, column)
        if field is None:
            return self, Turn("该位置放不下，请换列或旋转后重试。")
        field, count = harvest(field)
        points = 1 + 10 * count**2
        game = Garden(
            field,
            rng.randrange(len(SHAPES)),
            self.score + points,
            self.moves + 1,
            replace(self, previous=None),
        )
        caption = f"收获 {count} 片花圃，获得 {points} 分。" if count else "种植成功，获得 1 分。"
        if not game.playable():
            return None, game.board(caption + "下一块已无处可放，游戏结束。", ended=True)
        return game, game.board(caption)
