"""Local image and speech fixtures only. No QQ calls and no external voice library."""

import asyncio
import io
import json
import subprocess
import sys
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image as Pillow

from framework.clients import media
from framework.clients.jobs import JobQueue, QueueFull
from framework.clients.media import MediaClient
from framework.clients.reply import DeliveryFailed, ReplyClient, UnsupportedContent
from framework.integration.media_worker import mirror
from framework.integration.platforms.qq_messages import build_qq_reply
from framework.messages import Image, Message, SendTarget, Voice
from framework.services.media import MediaService

from .conftest import ROOT, USER
from .test_render_processes import until
from .test_reply import event


def pixels():
    image = Pillow.new("RGBA", (5, 3))
    image.putdata([(i, 0, 0, 255 if i != 2 else 64) for i in range(15)])
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("direction", "row", "column"),
    [
        ("l", [0, 1, 2, 1, 0], [0, 5, 10]),
        ("r", [4, 3, 2, 3, 4], [4, 9, 14]),
        ("t", [0, 1, 2, 3, 4], [0, 5, 0]),
        ("b", [10, 11, 12, 13, 14], [10, 5, 10]),
    ],
)
def test_mirror_preserves_odd_size_centre_and_alpha(tmp_path, direction, row, column):
    destination = tmp_path / "result"
    mirror(io.BytesIO(pixels()), destination, direction)
    with Pillow.open(destination) as image:
        assert image.size == (5, 3)
        assert [image.getpixel((x, 0))[0] for x in range(5)] == row
        assert [image.getpixel((0, y))[0] for y in range(3)] == column
        if direction != "b":
            assert image.getpixel((2, 0))[3] == 64


def test_gif_order_duration_and_frame_budget(tmp_path):
    frames = [Pillow.new("RGB", (4, 2), (i * 2, 0, 0)) for i in range(97)]
    source, dest = tmp_path / "input", tmp_path / "output"
    frames[0].save(source, "GIF", save_all=True, append_images=frames[1:3], duration=[70, 130, 90], loop=2)
    mirror(source, dest, "t")
    with Pillow.open(dest) as output:
        assert output.n_frames == 3 and output.info["loop"] == 2
        for i, delay in enumerate([70, 130, 90]):
            output.seek(i)
            assert output.info["duration"] == delay
            assert output.convert("RGB").getpixel((0, 0))[0] == 2 * i
    frames[0].save(source, "GIF", save_all=True, append_images=frames[1:])
    with pytest.raises(ValueError, match="budget"):
        mirror(source, dest, "b")


@pytest.fixture
async def worker(tmp_path):
    jobs = JobQueue(workers=2, capacity=3, timeout=20)
    await jobs.start()
    try:
        yield MediaService(MediaClient(jobs), tmp_path / "voices")
    finally:
        await jobs.close()


async def test_actor_isolation_multiples_and_failed_media_refund(worker, tmp_path):
    source = tmp_path / "input.png"
    data = pixels()
    source.write_bytes(data)
    message = Message("text", Image("https://example.org/a.png"), Image(source), Image(data))
    for mode, count in (("z", 1), ("l", 0), ("r", 1000)):
        assert "次数范围" in worker.configure(USER, mode, count)
    assert "左侧" in worker.configure(USER, "L", 1)
    code = Message(Image(data, allow_transform=False))
    async with worker.prepare(USER, code) as original:
        assert original is code
    async with worker.prepare(ROOT, message) as other:
        assert other is message
    async with worker.prepare(USER, Message(Image(b"bad"))) as bad:
        assert bad.parts[0].source == b"bad"
    async with worker.prepare(USER, message) as first:
        assert first.parts[:2] == message.parts[:2]
        assert first.parts[3] == message.parts[3]
        with Pillow.open(io.BytesIO(first.parts[2].source)) as image:
            assert image.getpixel((4, 0)) == image.getpixel((0, 0))
    async with worker.prepare(USER, message) as last:
        assert last is message
    assert source.read_bytes() == data


async def test_send_failed_and_cancelled_or_reconfigured_reservation(tmp_path):
    service = MediaService(AsyncMock(), tmp_path)
    service.client.mirror.return_value = b"mirrored"
    service.configure(USER, "r", 1)
    start, resume = asyncio.Event(), asyncio.Event()
    original = Message(Image(b"original"))

    async def hold():
        async with service.prepare(USER, original) as msg:
            assert msg.parts[0].source == b"mirrored"
            start.set()
            await resume.wait()

    task = asyncio.create_task(hold())
    await start.wait()
    async with service.prepare(USER, original) as concurrent:
        assert concurrent is original
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    adapter = SimpleNamespace(get_name=lambda: "Probe")
    bot = SimpleNamespace(adapter=adapter, send=AsyncMock(side_effect=OSError("private")))
    client = ReplyClient()
    client.register("Probe", AsyncMock(side_effect=lambda event, message, at: message), AsyncMock())
    client.image_filter = lambda event, message: service.prepare(USER, message)
    with pytest.raises(DeliveryFailed):
        await client.send(original, bot=bot, event=object())
    bot.send.side_effect = None
    await client.send(original, bot=bot, event=object())
    assert bot.send.await_args.args[1].parts[0].source == b"mirrored"
    await client.send(original, bot=bot, event=object())
    assert bot.send.await_args.args[1] is original
    service.configure(USER, "r", 2)
    with pytest.raises(RuntimeError):
        async with service.prepare(USER, original):
            service.configure(USER, "i", 1)
            raise RuntimeError
    async with service.prepare(USER, original) as reset:
        assert reset is original
    service.configure(USER, "b", 1)
    await client.send_to(original, SendTarget("Probe", "group", "room"), bot=bot)
    async with service.prepare(USER, original) as passive:
        assert passive.parts[0].source == b"mirrored"


def wav(file, seconds=0.12, stereo=False):
    file.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(file), "wb") as out:
        out.setparams((2 if stereo else 1, 2, 16000, 0, "NONE", "test"))
        out.writeframes(bytes(int(16000 * seconds) * 2 * (2 if stereo else 1)))


async def test_real_bounded_silk_and_missing_or_unsafe_assets(worker, tmp_path, monkeypatch):
    pytest.importorskip("pilk")
    root = worker.voices
    assert "素材" in await worker.speak("你")
    wav(root / "sources/ni.wav", stereo=True)
    wav(root / "sources/ei.wav")
    wav(root / "ysddSources/local.wav")
    (root / "dictionary.json").write_text('{"a":"ei"}')
    table = root / "ysddTable.json"
    table.write_text(json.dumps({"你好": "local", "你好啊": "local"}))
    original = media.run_process
    workspaces = []

    async def run(*args, **kwargs):
        workspaces.append(kwargs["cwd"])
        return await original(*args, **kwargs)

    monkeypatch.setattr(media, "run_process", run)
    first, second = await asyncio.gather(worker.speak("你好啊，A"), worker.speak("你"))
    assert isinstance(first, Voice) and first.data.startswith(b"\x02#!SILK_V3")
    assert isinstance(second, Voice) and 10 < len(second.data) < len(first.data)
    assert len(set(workspaces)) == 2
    wav(tmp_path / "escape.wav")
    table.write_text(json.dumps({"你好": "../../escape"}))
    assert "素材" in await worker.speak("你好")
    wav(root / "sources/ni.wav", seconds=13)
    assert "超限" in await worker.speak("你你")
    assert all(not p.exists() for p in workspaces)


async def test_voice_queue_cancel_and_workspace_cleanup(worker, monkeypatch):
    client = worker.client
    started = asyncio.Event()
    work = []

    async def stall(*args, **kwargs):
        work.append(kwargs["cwd"])
        started.set()
        await asyncio.Future()

    monkeypatch.setattr(media, "run_process", stall)
    task = asyncio.create_task(worker.speak("秘密文本"))
    await started.wait()
    assert (work[0] / "options.json").is_file()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await until(lambda: not work[0].exists())
    monkeypatch.setattr(client, "speech", AsyncMock(side_effect=QueueFull()))
    assert "繁忙" in await worker.speak("hello")
    client.speech.side_effect = ImportError
    assert "voice" in await worker.speak("hello")
    assert "80" in await worker.speak("x" * 81)
    assert "80" in await worker.speak("   ")


async def test_voice_requires_advertised_capability_and_standalone_passive_message():
    with pytest.raises(ValueError):
        Voice(b"")
    voice = Voice(b"encoded")
    with pytest.raises(UnsupportedContent):
        await build_qq_reply(event(), Message("text", voice), False)
    with pytest.raises(UnsupportedContent):
        await build_qq_reply(SendTarget("QQ", "c2c", "user"), Message(voice), False)
    client = ReplyClient()
    client.register("TextOnly", AsyncMock(), AsyncMock())
    assert not client.supports("TextOnly", Voice)


def test_qq_media_end_to_end():
    result = subprocess.run(
        [sys.executable, "-m", "tests.media_probe"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        encoding="utf-8",
        timeout=40,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "media-ok" in result.stdout


@pytest.mark.parametrize("poster", [True, False])
def test_apng_poster_is_not_an_animation_frame(tmp_path, poster):
    source, dest = tmp_path / "input.png", tmp_path / "result.gif"
    frames = [Pillow.new("RGBA", (5, 3), color) for color in ("red", "green", "blue")]
    frames[0 if poster else 1].save(
        source,
        "PNG",
        save_all=True,
        default_image=poster,
        append_images=frames[1 if poster else 2 :],
        duration=[140, 220],
        loop=3,
    )
    mirror(source, dest, "l")
    with Pillow.open(dest) as result:
        assert result.n_frames == 2 and result.info["loop"] == 3
        for i, duration in enumerate((140, 220)):
            result.seek(i)
            assert result.info["duration"] == duration
            assert result.convert("RGBA").getpixel((2, 1)) == frames[i + 1].getpixel((2, 1))


@pytest.mark.parametrize("rate", [8000, 16000, 24000, 44100, 48000])
@pytest.mark.parametrize("ms", [20, 200])
def test_silk_keeps_the_last_resampled_frame(tmp_path, rate, ms):
    pilk = pytest.importorskip("pilk")
    from framework.voice import synthesize

    source = tmp_path / "sources"
    source.mkdir()
    with wave.open(str(source / "ni.wav"), "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", "test"))
        out.writeframes(bytes(rate * ms // 1000 * 2))
    synthesize(tmp_path, "你", tmp_path)
    assert pilk.get_duration(str(tmp_path / "result")) == ms
