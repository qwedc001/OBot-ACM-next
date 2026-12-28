"""Local synthetic score sheets, native reply scope and opt-in version metadata."""

import asyncio
import io
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from nonebot.adapters.qq.bot import _check_reply
from nonebot.adapters.qq.event import AtMessageCreateEvent, DirectMessageCreateEvent
from PIL import Image, ImageDraw

from framework.clients.arc_version import ArcVersionClient
from framework.clients.http import UpstreamError
from framework.clients.hydro import PublicTransport
from framework.clients.jobs import JobQueue
from framework.clients.ocr import OcrClient
from framework.integration.platforms.qq import QQPlatform
from framework.rhythm import Cell, Header, Result, SheetError, header_value, score_bonus, score_value
from framework.rhythm.sheet import DIGITS, MAX_BYTES, POTENTIAL, read_sheet
from framework.services.rhythm import RhythmService

from .test_qq_attachments import KINDS, REFERENCE_URL, URL, event


def test_fixed_layout_decimals_clear_types_and_seven_digit_scores():
    assert Cell.parse("Potential １O，1 > I2.3OOO PM") == Cell(12.3, 10.1, "PM")
    assert Cell.parse("Potential: 9.7 > 091234TL") == Cell(9.1234, 9.7, "TL")
    assert Cell.parse("Potential 14.5 > 16.1234") == Cell()
    assert Cell.parse("Potential 10.1 > ? NC") == Cell(None, 10.1, "NC")
    assert header_value("１２，３００００") == header_value("1230000") == 12.3
    assert header_value("21.00000") is None
    assert score_value("9'968'409") == 9_968_409
    assert score_value("10,000,000") == 10_000_000
    assert score_value("9OOO999") is score_value("11,000,001") is None


def test_score_breakpoints_and_correcting_an_out_of_order_reading():
    assert [score_bonus(s, "TL") for s in (9_500_000, 9_800_000, 9_900_000, 10_000_000)] == [0, 1, 1.5, 2]
    assert score_bonus(10_000_001, "PM") == 2.2
    assert Cell(None, 10.1, "PM").reconcile(10_000_000) == Cell(12.3, 10.1, "PM")
    assert Cell(11.3, 10.1, "PM").reconcile(10_000_000, 12.4, 12.2) == Cell(12.3, 10.1, "PM")
    assert Cell(11.3, 10.1, "PM").reconcile(10_000_000, 11.4, 11.2) == Cell(11.3, 9.1, "PM")
    assert "0.0000" in RhythmService.single(2, 0, "TL")
    assert "定数须" in RhythmService.single(10, 11_000_001, "TL")


def test_sort_before_b50_b30_and_only_count_existing_clear_bonuses():
    partial = Result.convert([Cell(10, 8, "PM"), Cell(), Cell(12, 10, "TL")])
    assert partial.new_ptt == pytest.approx(44 / 60)
    assert partial.old_ptt == pytest.approx((44 - 0.4) / 40)
    assert partial.top10 == pytest.approx(2.2)
    report = partial.report(Header(best=2))
    assert "2/50" in report and "按 0" in report and "不一致" in report
    assert "1. 10.0 → 12.0000  TL" in report
    assert "非 TL 估算" in Result.convert([Cell(10)]).report(Header())
    full = Result.convert([Cell(8, 7, "NC")] * 40 + [Cell(12, 10, "TL")] * 10)
    assert full.old_ptt == pytest.approx((12 * 20 + 7.8 * 20) / 40)
    assert full.new_ptt == pytest.approx((12 * 20 + 8 * 40) / 60)
    assert not full.problems(Header(full.top10, full.new_ptt, full.top50))


def png(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_dark_sheet_tries_inverse_and_recovers_missing_potential_by_score():
    image = Image.new("L", (1920, 1750))
    draw = ImageDraw.Draw(image)
    for point in [(100, 302), (140, 502), (140, 472)]:
        x, y = point
        draw.rectangle((x, y, x + 25, y + 6), fill=255)
    calls = []

    def recognize(line, allowlist):
        calls.append(allowlist)
        light = line.getpixel((0, 0)) == 255
        if allowlist == DIGITS + ".,":
            return ("1.23000", 0.99) if light else ("1.00000", 0.1)
        if allowlist == POTENTIAL:
            return ("", 0) if light else ("Potential 10.1 > ? PM", 0.7)
        return "10'000'000", 0.95

    report = read_sheet(png(image), recognize)
    assert "1/50" in report and "10.1 → 12.3000  PM" in report and "不一致" not in report
    assert calls == [DIGITS + ".,"] * 2 + [POTENTIAL] * 2 + [DIGITS + "'"]


def test_blank_oversize_wrong_format_and_wrong_size_avoid_ocr():
    recognize = Mock()
    for data, error in [
        (b"x" * (MAX_BYTES + 1), "8 MiB"),
        (b"invalid", "无法读取"),
        (png(Image.new("L", (512, 512))), "1920"),
        (png(Image.new("L", (1920, 1750))), "没有识别到"),
    ]:
        with pytest.raises(SheetError, match=error):
            read_sheet(data, recognize)
    recognize.assert_not_called()


async def test_cancelling_a_sheet_stops_at_the_current_native_line(tmp_path, monkeypatch):
    ocr = OcrClient(tmp_path, enabled=True)
    started, resume = threading.Event(), threading.Event()
    calls = []

    def native(line, allowlist):
        calls.append(line)
        started.set()
        assert resume.wait(2)
        return "done", 1

    monkeypatch.setattr(ocr, "_latin_line", native)
    task = asyncio.create_task(ocr.read_latin_lines(lambda f: [f(i, DIGITS) for i in range(50)]))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        resume.set()
    assert await asyncio.wait_for(ocr.read_latin_lines(lambda f: f(100, DIGITS)), 2) == ("done", 1)
    assert calls == [0, 100]


async def test_cancelling_waiter_releases_worker_even_while_another_reader_holds_the_lock(
    tmp_path, monkeypatch
):
    client = OcrClient(tmp_path, enabled=True)
    started, released = asyncio.Event(), asyncio.Event()
    loop = asyncio.get_running_loop()
    read_lines = client._read_lines
    work = Mock()

    def tracked(*args):
        loop.call_soon_threadsafe(started.set)
        try:
            return read_lines(*args)
        finally:
            loop.call_soon_threadsafe(released.set)

    monkeypatch.setattr(client, "_read_lines", tracked)
    with client._lock:
        task = asyncio.create_task(client.read_latin_lines(work))
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(released.wait(), 2)
        work.assert_not_called()


async def test_ocr_failures_timeout_and_recovery_do_not_reveal_image_contents():
    jobs = JobQueue(workers=1, timeout=0.1)
    ocr = SimpleNamespace(enabled=True, read_latin_lines=AsyncMock())
    service = RhythmService(SimpleNamespace(download=AsyncMock(return_value=b"private")), jobs, ocr, None)
    assert "队列" in await service.recognize(URL)
    await jobs.start()

    async def slow(work):
        await asyncio.Event().wait()

    try:
        for failure, expected in [
            (ModuleNotFoundError("private"), "依赖"),
            (FileNotFoundError("private"), "英文模型"),
            (RuntimeError("private"), "识别失败"),
            (slow, "超时"),
        ]:
            ocr.read_latin_lines.side_effect = failure
            reply = await service.recognize(URL)
            assert expected in reply and "private" not in reply
        ocr.read_latin_lines.side_effect = None
        ocr.read_latin_lines.return_value = "ok"
        assert await service.recognize(URL) == "ok"
    finally:
        await jobs.close()


@pytest.mark.parametrize("kind", KINDS)
async def test_only_originating_c2c_quote_can_be_verified_without_group_id(kind):
    quoted = dict(
        content="quoted",
        msg_idx="ref",
        author={"user_openid": "synthetic-user"},
        attachments=[{"content_type": "image/png", "url": REFERENCE_URL}],
    )
    parsed = event(
        kind,
        message_type=103,
        message_scene={"source": "default", "ext": ["ref_msg_idx=ref"]},
        msg_elements=[quoted],
    )
    platform = QQPlatform()
    assert not platform.reply_image_attachments(parsed)
    await _check_reply(SimpleNamespace(), parsed)
    assert not platform.image_attachments(parsed)
    expected = (REFERENCE_URL,) if kind == KINDS[0] else ()
    assert platform.reply_image_attachments(parsed) == expected
    parsed.msg_elements.append(parsed.reply)
    assert not platform.reply_image_attachments(parsed)
    parsed.msg_elements.pop()
    parsed.message_scene.ext.append("ref_msg_idx=other")
    assert not platform.reply_image_attachments(parsed)


@pytest.mark.parametrize(
    "author, url",
    [
        (None, REFERENCE_URL),
        ({"user_openid": "other"}, REFERENCE_URL),
        ({"user_openid": "synthetic-user", "id": "other"}, REFERENCE_URL),
        ({"user_openid": "synthetic-user", "member_openid": "group-member"}, REFERENCE_URL),
        ({"user_openid": "synthetic-user"}, None),
        ({"user_openid": "synthetic-user"}, "https://example.com/test.png"),
    ],
)
async def test_unverifiable_author_or_cdn_never_exposes_a_quote(author, url):
    parsed = event(
        KINDS[0],
        message_type=103,
        message_scene={"source": "default", "ext": ["ref_msg_idx=ref"]},
        msg_elements=[
            dict(
                content="quoted",
                msg_idx="ref",
                author=author,
                attachments=[{"content_type": "image/png", "url": url}],
            )
        ],
    )
    await _check_reply(SimpleNamespace(), parsed)
    assert not QQPlatform().reply_image_attachments(parsed)


def test_guild_quotes_require_identical_message_channel_and_guild():
    platform = QQPlatform()
    data = dict(id="current", guild_id="guild", channel_id="channel", author={"id": "u"}, content="/arcb50")
    quoted = {**data, "id": "ref", "attachments": [{"url": REFERENCE_URL}]}
    payload = {**data, "message_reference": {"message_id": "ref"}, "reply": quoted}
    assert platform.reply_image_attachments(AtMessageCreateEvent.model_validate(payload)) == (REFERENCE_URL,)
    assert not platform.reply_image_attachments(DirectMessageCreateEvent.model_validate(payload))
    for field in ("guild_id", "channel_id", "id", "src_guild_id"):
        parsed = AtMessageCreateEvent.model_validate({**payload, "reply": {**quoted, field: "other"}})
        assert not platform.reply_image_attachments(parsed)
    unknown = AtMessageCreateEvent.model_validate({**payload, "src_guild_id": "other"})
    assert not platform.reply_image_attachments(unknown)
    current = AtMessageCreateEvent.model_validate({**payload, "attachments": [{"url": URL}]})
    assert platform.image_attachments(current) == (URL,)
    assert not platform.reply_image_attachments(current)


METADATA = "https://example.com/version.json"


async def test_versions_opt_in_and_cache_only_version_never_follow_package_urls():
    calls = []

    def api(request):
        calls.append(str(request.url))
        return httpx.Response(
            200, json={"success": True, "value": {"version": "6.1.2", "url": "https://example.com/private"}}
        )

    for source in (None, METADATA):
        client = ArcVersionClient(source, transport=httpx.MockTransport(api))
        service = RhythmService(None, None, None, client)
        try:
            replies = await asyncio.gather(service.version(), service.version())
            assert replies[0] == replies[1] == await service.version()
            assert ("v6.1.2" if source else "暂未配置") in replies[0]
            assert "private" not in replies[0]
        finally:
            await client.close()
    assert calls == [METADATA]


@pytest.mark.parametrize(
    "source",
    [
        "http://example.com",
        "https://user@example.com",
        METADATA + "?token=private",
        METADATA + "#fragment",
        "https://example.com:8443",
    ],
)
async def test_invalid_version_endpoint_never_sends(source):
    send = Mock()
    client = ArcVersionClient(source, transport=httpx.MockTransport(send))
    try:
        with pytest.raises(UpstreamError):
            await client.version()
        send.assert_not_called()
    finally:
        await client.close()


async def test_non_public_addresses_rejected_before_sending():
    send = Mock()
    transport = PublicTransport(
        delegate=httpx.MockTransport(send), resolver=AsyncMock(return_value=["127.0.0.1"])
    )
    client = ArcVersionClient(METADATA, transport=transport)
    try:
        assert "暂时不可用" in await RhythmService(None, None, None, client).version()
        send.assert_not_called()
    finally:
        await client.close()


async def test_invalid_metadata_redirects_size_and_unsuccessful_responses_not_cached():
    responses = iter(
        [
            httpx.Response(302, headers={"location": "https://example.com/private"}),
            httpx.Response(200, content=b" " * 16385),
            httpx.Response(200, json={"success": False, "value": {"version": "1.2"}}),
            httpx.Response(200, json={"success": True, "value": {"version": "1.private.example.com"}}),
            httpx.Response(200, json={"success": True, "value": {"version": "1.2-beta"}}),
        ]
    )
    client = ArcVersionClient(METADATA, transport=httpx.MockTransport(lambda req: next(responses)))
    try:
        for _ in range(4):
            with pytest.raises(UpstreamError):
                await client.version()
        assert await client.version() == "1.2-beta"
    finally:
        await client.close()


def test_real_rhythm_matcher_and_synthetic_qq_attachments():
    root = Path(__file__).resolve().parents[3]
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "tests.rhythm_probe"],
        cwd=root,
        env={**os.environ, "PYTHONPATH": os.pathsep.join((str(root), str(root / "apps/bot")))},
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "rhythm ok" in result.stdout


@pytest.mark.parametrize("ocr", ["10.t", "10.T", "1t.1", "10.İ", "10.ı", "10.?"])
def test_one_uncertain_constant_does_not_discard_the_sheet(ocr):
    image = Image.new("L", (1920, 1750))
    for x in (140, 515):
        ImageDraw.Draw(image).rectangle((x, 502, x + 25, 508), fill=255)
    values = iter(["11.0", ocr])

    def recognize(line, allowed):
        assert allowed == POTENTIAL
        return f"Potential {next(values)} > 12.3000 PM", 0.92

    result = read_sheet(png(image), recognize)
    assert "识别到 2/50" in result and "核对" in result
    cell = Cell.parse(f"POTENTIAL {ocr} > 12.3000 PM")
    expected = {"10.t": 10.1, "10.T": 10.1, "1t.1": 11.1}
    assert cell == Cell(12.3, expected.get(ocr), "PM")


def test_uncertain_digit_map_applies_to_scores_and_invalid_cells_are_local():
    assert header_value("t2.30000") == 12.3
    assert Cell.parse("Potential ?.İ > unreadable") == Cell()
