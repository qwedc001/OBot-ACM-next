"""Speak using an operator-supplied local library of licensed spoken WAV clips."""

import json
import re
import wave
from pathlib import Path

SAMPLE_RATE = 24000
FRAME_BYTES = SAMPLE_RATE * 2 // 50  # SILK consumes 20 ms of signed 16-bit mono PCM at a time.
MAX_SECONDS = 24
MAX_CHARS = 80


def _table(path: Path):
    if not path.exists():
        return {}
    if path.is_symlink() or path.stat().st_size > 128 * 1024:
        raise ValueError("Invalid pronunciation table")
    table = json.loads(path.read_text(encoding="utf-8-sig"))
    if (
        not isinstance(table, dict)
        or len(table) > 1024
        or not all(
            isinstance(k, str) and 0 < len(k) <= MAX_CHARS and isinstance(v, str) and 0 < len(v) <= 64
            for k, v in table.items()
        )
    ):
        raise ValueError("Invalid pronunciation table")
    return {k.lower(): v for k, v in table.items()}


def _clips(root, text):
    from pypinyin import lazy_pinyin

    dictionary = _table(root / "dictionary.json")
    phrases = _table(root / "ysddTable.json")
    keys = sorted(phrases, key=len, reverse=True)
    rest = text.lower()
    while rest:
        match = next((key for key in keys if rest.startswith(key)), None)
        if match:
            yield "ysddSources", phrases[match]
            rest = rest[len(match) :]
            continue
        char, rest = rest[0], rest[1:]
        if char.isspace() or (not char.isalnum() and char not in dictionary):
            yield None
            continue
        for part in lazy_pinyin(dictionary.get(char, char)):
            for word in part.split():
                yield "sources", word


def _pcm(file):
    import audioop

    with wave.open(str(file), "rb") as wav:
        channels, width, rate, frames = wav.getparams()[:4]
        if channels not in (1, 2) or not 8000 <= rate <= 48000 or not 0 < frames <= rate * MAX_SECONDS:
            raise ValueError("Unsupported WAV format")
        chunk = wav.readframes(frames)
        if len(chunk) != frames * width * channels or width not in (1, 2, 3, 4):
            raise ValueError("Invalid WAV data")
        if width == 1:
            chunk = audioop.bias(chunk, 1, -128)
        if width != 2:
            chunk = audioop.lin2lin(chunk, width, 2)
        if channels == 2:
            chunk = audioop.tomono(chunk, 2, 0.5, 0.5)
        if rate != SAMPLE_RATE:
            chunk, _ = audioop.ratecv(chunk, 2, 1, rate, SAMPLE_RATE, None)
        return chunk


def synthesize(root: Path, text: str, work: Path):
    import pilk

    if not text.strip() or len(text) > MAX_CHARS:
        raise ValueError("Invalid speech length")
    pcm = bytearray()
    spoken = False
    for index, clip in enumerate(_clips(root, text)):
        if index >= MAX_CHARS * 2:
            raise ValueError("Too many speech segments")
        if clip is None:
            pcm.extend(bytes(SAMPLE_RATE // 4))
        else:
            folder, name = clip
            if not re.fullmatch(r"[\w -]{1,64}", name):
                raise ValueError("Invalid clip name")
            file = root / folder / (name + ".wav")
            if file.is_symlink() or file.parent.is_symlink() or not file.is_file():
                raise ValueError("Missing clip")
            pcm.extend(_pcm(file))
            spoken = True
        if len(pcm) > MAX_SECONDS * SAMPLE_RATE * 2:
            raise ValueError("Speech exceeds duration")
    if not spoken:
        raise ValueError("No speech")
    # Resampling can leave the last frame one or two samples short. Pad the final track once.
    pcm.extend(bytes(-len(pcm) % FRAME_BYTES))
    if len(pcm) > MAX_SECONDS * SAMPLE_RATE * 2:
        raise ValueError("Speech exceeds duration")
    source, output = work / "input.pcm", work / "result"
    source.write_bytes(pcm)
    pilk.encode(str(source), str(output), pcm_rate=SAMPLE_RATE, tencent=True)
    with output.open("rb") as encoded:
        if encoded.read(10) != b"\x02#!SILK_V3" or not encoded.read(1):
            raise ValueError("No voice output")
