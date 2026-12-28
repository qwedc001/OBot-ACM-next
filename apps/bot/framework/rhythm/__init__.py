"""Best50 validation and conversion for the legacy Yurisaki score sheet."""

import re
from dataclasses import dataclass, replace
from unicodedata import normalize

# Common OCR confusions on the 13 px Potential line.
_REPLACEMENTS = dict.fromkeys("IilL|Tt", "1") | dict.fromkeys("oO", "0")
_DIGIT = rf"[0-9{re.escape(''.join(_REPLACEMENTS))}]"
_FIX = str.maketrans(_REPLACEMENTS)
_SEP = r"[.,\s–—-]"
_CONSTANT = re.compile(rf"(?i:potential)\s*:?\s*({_DIGIT}{{1,2}})\s*{_SEP}\s*({_DIGIT})(?!{_DIGIT})")
_CLEAR = re.compile(r"(TL|NC|HC|EC|FR|PM)\s*$", re.I)


class SheetError(Exception):
    """A safe explanation for the person who provided the score sheet."""


def _decimal(text: str, places: int) -> float | None:
    digits = rf"({_DIGIT}{{1,2}})"
    fraction = rf"({_DIGIT}{{{places}}})"
    for delimiter in (rf"\s*{_SEP}\s*", ""):
        match = re.search(rf"(?<!{_DIGIT}){digits}{delimiter}{fraction}(?!{_DIGIT})", text)
        if match:
            return float(".".join(match.groups()).translate(_FIX))
    return None


def header_value(text: str) -> float | None:
    text = normalize("NFKC", text).strip()
    value = _decimal(text, 5)
    if value is None:
        value = _decimal(text, 4)
    return value if value is not None and 0 < value < 20 else None


def score_value(text: str) -> int | None:
    digits = re.sub(r"['\s,]", "", normalize("NFKC", text))
    # Seven digits below ten million, eight for a full score.
    if not re.fullmatch("[0-9]{7,8}", digits):
        return None
    score = int(digits)
    return score if score <= 11_000_000 else None


def score_bonus(score: int, clear: str) -> float:
    extra = 0 if clear == "TL" else 0.2
    if score >= 10_000_000:
        return 2 + extra
    if score >= 9_800_000:
        return 1 + (score - 9_800_000) / 200_000 + extra
    return (score - 9_500_000) / 300_000 + extra


@dataclass(frozen=True)
class Cell:
    ptt: float | None = None
    constant: float | None = None
    clear: str = ""

    @classmethod
    def parse(cls, text: str):
        text = normalize("NFKC", text).strip()
        constant = None
        if match := _CONSTANT.search(text):
            value = float(".".join(match.groups()).translate(_FIX))
            if 0 < value <= 13:
                constant = value
            text = text[match.end() :]
        clear = _CLEAR.search(text)
        if clear:
            text = text[: clear.start()]
        ptt = _decimal(text.rsplit(">", 1)[-1], 4)
        return cls(
            ptt if ptt is not None and 0 <= ptt <= 15 else None,
            constant,
            clear[1].upper() if clear else "",
        )

    def reconcile(self, score: int, before: float = 15, after: float = 0):
        bonus = score_bonus(score, self.clear)
        computed = round(max(0, self.constant + bonus), 4) if self.constant is not None else None
        if self.ptt is None:
            return replace(self, ptt=computed)
        if computed is not None and abs(computed - self.ptt) <= 1e-4:
            return self
        inferred = self.ptt - bonus
        plausible = 0.3 <= inferred <= 13.6 and abs(inferred - round(inferred, 1)) <= 2e-4
        if (
            computed is not None
            and after <= computed <= before
            and (not plausible or not after <= self.ptt <= before)
        ):
            return replace(self, ptt=computed)
        if plausible:
            return replace(self, constant=round(inferred, 1))
        return self


@dataclass(frozen=True)
class Header:
    top10: float | None = None
    best: float | None = None
    top50: float | None = None


@dataclass(frozen=True)
class Result:
    ranked: tuple[Cell, ...]
    new_ptt: float
    old_ptt: float
    top10: float
    top30: float
    top50: float

    @classmethod
    def convert(cls, cells):
        ranked = tuple(sorted((c for c in cells if c.ptt is not None), key=lambda c: -c.ptt)[:50])
        b10, b30, b50 = (sum(c.ptt for c in ranked[:n]) for n in (10, 30, 50))
        # Only populated, non-TL slots receive the newer 0.2 clear bonus.
        bonus = sum(0.2 for c in ranked[:30] + ranked[:10] if c.clear != "TL")
        return cls(ranked, (b50 + b10) / 60, max(0, (b30 + b10 - bonus) / 40), b10 / 10, b30 / 30, b50 / 50)

    def problems(self, header: Header) -> list[str]:
        if header == Header():
            return ["未识别到图注，无法核对结果。"]
        return [
            f"{label} 重算 {actual:.5f} 与图注 {expected:.5f} 不一致。"
            for label, actual, expected, tolerance in (
                ("B50", self.top50, header.top50, 0.003 / 50),
                ("B10", self.top10, header.top10, 0.003 / 10),
                ("PTT", self.new_ptt, header.best, 0.0001),
            )
            if expected is not None and abs(actual - expected) > tolerance
        ]

    def report(self, header: Header) -> str:
        if not self.ranked:
            raise SheetError("没有识别到单曲 Potential，请重新上传 Yurisaki Best50 原图。")
        problems = self.problems(header)
        if any(not c.clear for c in self.ranked[:30]):
            problems.append("部分通关类型无法确认，旧版换算按非 TL 估算。")
        lines = ["[六字游戏] B50 → B30"]
        if problems:
            lines.append("识别校验未通过，结果仅供参考。")
        lines.extend(
            (
                f"现 B50 PTT {self.new_ptt:.5f}",
                f"旧 B30 PTT {self.old_ptt:.5f}",
                f"Best10 Avg {self.top10:.5f}",
                f"Best30 Avg {self.top30:.5f}",
                f"Best50 Avg {self.top50:.5f}",
                f"识别到 {len(self.ranked)}/50 首",
            )
        )
        if len(self.ranked) < 50:
            lines.append("未识别的格子按 0 计算，请核对原图。")
        lines.append("\n前 10 首")
        for rank, cell in enumerate(self.ranked[:10], 1):
            constant = "?" if cell.constant is None else f"{cell.constant:.1f}"
            lines.append(f"{rank}. {constant} → {cell.ptt:.4f}  {cell.clear or '?'}")
        return "\n".join([*lines, *problems])
