"""Public fields, expiry and real worker-rendered cards using synthetic pages only."""

import asyncio
import io
import json
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError

from framework import __version__
from framework.catalog import CommandCatalog, CommandDirectory, CommandSpec
from framework.clients.artifacts import ArtifactUnavailable
from framework.clients.http import HttpClient, UpstreamError
from framework.clients.uptime import FRESH_SECONDS, Monitor, StatusPage, UptimeClient
from framework.config import Settings
from framework.contracts import Role, SceneKind
from framework.services.info import EXPIRED, InfoService

from .conftest import ROOT
from .test_boards import context
from .test_takumi import renderer as renderer

NOW = 1800000000
PAGE = "Example_Page-1"


def catalogue():
    commands = CommandCatalog()
    commands.register(CommandSpec("help", "help", "help", "帮助", directory=()))
    for name, label in (("cp", "算法竞赛"), ("fun", "趣味工具"), ("info", "公开信息")):
        commands.register_directory(CommandDirectory((name,), label))
        commands.register(CommandSpec(f"{name}.one", name, "one", "入口"))
    commands.register(CommandSpec("admin.only", "admin", "only", "private", permission=Role.SUPERUSER))
    commands.register(CommandSpec("staff.only", "staff", "only", "private", hidden=True))
    commands.register(
        CommandSpec(
            "scoped.only",
            "scoped",
            "only",
            "private",
            scene_permissions=((SceneKind.GROUP, Role.GROUP_ADMIN),),
        )
    )
    return commands


def settings(**kwargs):
    return Settings(obot_uptime_page_id=PAGE, **kwargs)


def response():
    return {
        "private": "not public",
        "psp": {
            "monitors": [
                {
                    "name": "private-host",
                    "url": "https://internal.example.org",
                    "statusClass": "success",
                    "dailyRatios": [
                        {"ratio": value} for value in ["100", 99.8, 98, 90, -1, 101, None, True, "nan"]
                    ]
                    + [{"label": "black", "ratio": "100"}],
                },
                {"name": "not-public", "statusClass": "danger"},
            ]
        },
    }


@pytest.mark.parametrize("value", ["", "../../example", "https://example.org", "a?b", "a" * 65])
def test_page_must_be_an_id(value):
    with pytest.raises(ValidationError):
        Settings(obot_uptime_page_id=value)


async def test_missing_page_and_unknown_monitors_are_not_healthy():
    http = AsyncMock()
    uptime = UptimeClient(http, Settings())
    info = InfoService(catalogue(), Mock(), uptime)
    assert "暂未配置" in "".join(await info.external_status(context()))
    http.download.assert_not_awaited()
    await uptime.close()
    http.download.return_value = json.dumps(
        {"psp": {"monitors": [{"name": "private", "statusClass": "new"}]}}
    )
    uptime = UptimeClient(http, settings())
    try:
        page = await uptime.current()
        assert page.monitors == (Monitor("服务 1", "未知", ()),)
        info = InfoService(catalogue(), Mock(), uptime)
        text = "".join(await info.external_status(context(), image_available=False))
        assert "未知" in text and "正常" not in text and "private" not in text
    finally:
        await uptime.close()


async def test_coalesced_public_page_masks_source_and_expired_state(monkeypatch):
    now, requests = [NOW], []
    monkeypatch.setattr("framework.clients._cache.monotonic", lambda: now[0])

    def fetch(request):
        requests.append(request)
        if len(requests) != 1:
            return httpx.Response(503, text="sensitive provider failure")
        return httpx.Response(200, json=response())

    http = HttpClient(transport=httpx.MockTransport(fetch))
    uptime = UptimeClient(
        http, settings(obot_uptime_labels={"private-host": "公开查询"}), clock=lambda: now[0]
    )
    info = InfoService(catalogue(), Mock(), uptime)
    try:
        first, second = await asyncio.gather(uptime.current(), uptime.current())
        assert first is second and len(requests) == 1
        assert str(requests[0].url) == f"https://stats.uptimerobot.com/api/getMonitorList/{PAGE}"
        assert first.monitors == (
            Monitor("公开查询", "正常", (100, 99.8, 98, 90, None, None, None, None, None, None)),
        )
        now[0] += FRESH_SECONDS - 1
        text = "".join(await info.external_status(context(), image_available=False))
        assert "公开查询" in text and "正常" in text and "北京时间" in text
        assert all(token not in text for token in (PAGE, "private", "example.org", "异常"))
        assert len(requests) == 1
        now[0] += 1
        assert await info.external_status(context()) == (EXPIRED,)
        assert len(requests) == 2
    finally:
        await uptime.close()
        await http.close()


@pytest.mark.parametrize(
    "data", [b"broken", b"{}", b'{"psp":{"monitors":{}}}', b'{"psp":{"monitors":[null]}}']
)
async def test_malformed_website_is_not_a_green_status(data):
    http = AsyncMock()
    http.download.return_value = data
    uptime = UptimeClient(http, settings())
    try:
        info = InfoService(catalogue(), Mock(), uptime)
        assert "暂时无法获取" in "".join(await info.external_status(context()))
        http.download.side_effect = UpstreamError("private upstream detail")
        assert "private" not in "".join(await info.external_status(context()))
        http.download.side_effect = None
        http.download.return_value = b'{"psp":{"monitors":[]}}'
        assert "没有可公开展示" in "".join(await info.external_status(context()))
    finally:
        await uptime.close()


def monitor_page():
    return StatusPage(
        NOW,
        (
            Monitor("比赛查询", "正常", (100,) * 26 + (98.0, 92.5, None, 100.0)),
            Monitor("训练榜单", "异常", (99.9, 99.2, 100, 99.9, 90, 0)),
            Monitor("公开文档", "暂停", ()),
        ),
    )


async def test_about_is_public_even_for_superuser_and_render_expiry_discards_status():
    renderer = Mock()
    renderer.render_pages = AsyncMock(side_effect=ValueError("private local error"))
    uptime = Mock()
    uptime.current = AsyncMock(return_value=monitor_page())
    uptime.fresh.side_effect = (True, False)
    service = InfoService(catalogue(), renderer, uptime)
    ctx = context(ROOT, Role.SUPERUSER, "room")
    text = "".join(await service.about(ctx))
    assert __version__ in text and "4 条公开指令" in text and "图片暂不可用" in text
    actor, key, model = renderer.render_pages.await_args.args
    assert actor == ROOT and key == "about"
    assert all(name not in text + repr(model) for name in ("admin", "staff", "scoped", "private", "room"))
    assert await service.external_status(ctx) == (EXPIRED,)


async def test_real_public_cards_in_worker(renderer, tmp_path):
    uptime = Mock()
    uptime.current = AsyncMock(return_value=monitor_page())
    uptime.fresh.return_value = True
    service = InfoService(catalogue(), renderer, uptime)
    ctx = context(ROOT, Role.SUPERUSER, "room")
    for name, method in (("about", service.about), ("uptime", service.external_status)):
        (message,) = await method(ctx)
        data = message.parts[1].source
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
            assert image.format == "PNG" and 640 <= image.height < 8192
            assert image.width == (1304 if name == "about" else 1728)
        (tmp_path / f"{name}.png").write_bytes(data)


async def test_public_status_paginates_complete_monitor_rows(renderer):
    uptime = Mock()
    uptime.current = AsyncMock(
        return_value=StatusPage(NOW, tuple(Monitor(f"公开服务 {i}", "正常", (100,) * 30) for i in range(36)))
    )
    uptime.fresh.return_value = True
    service = InfoService(catalogue(), renderer, uptime)
    messages = await service.external_status(context())
    assert len(messages) > 1
    for index, message in enumerate(messages, 1):
        caption, picture = message.parts
        assert caption.content.endswith(f"{index}/{len(messages)}")
        with Image.open(io.BytesIO(picture.source)) as image:
            image.verify()
            assert image.width == 1728 and image.height <= 8192


async def test_expired_artifact_discards_partial_pages_before_safe_fallback():
    renderer = Mock()
    renderer.render_pages = AsyncMock(return_value=[Mock(id="first"), Mock(id="second")])
    renderer.artifacts.read = AsyncMock(side_effect=[b"rendered", ArtifactUnavailable("private")] * 3)
    uptime = Mock()
    uptime.current = AsyncMock(return_value=monitor_page())
    uptime.fresh.side_effect = (True, True, True, False)
    service = InfoService(catalogue(), renderer, uptime)
    ctx = context(ROOT, Role.SUPERUSER, "room")
    about = "".join(await service.about(ctx))
    assert __version__ in about and "图片暂不可用" in about and "private" not in about
    status = "".join(await service.external_status(ctx))
    assert "图片暂不可用" in status and "比赛查询" in status
    assert await service.external_status(ctx) == (EXPIRED,)
    assert uptime.current.await_count == 2


def test_uptime_titles_do_not_claim_that_paused_or_unknown_monitors_are_healthy():
    from framework.views.ops import _heading

    assert _heading({"正常"})[0] == "所有服务均正常运行"
    assert _heading({"正常", "异常"})[0] == "部分服务异常"
    for status in ("暂停", "未知"):
        assert _heading({"正常", status})[0] == "外部服务状态"


def test_uptime_preserves_the_original_daily_colour_bands_and_height_curve():
    from framework.views.ops import _bar

    assert _bar(None) == {"color": "#c7c7c7", "height": 300}
    assert _bar(0) == {"color": "#d9363e", "height": 60}
    assert _bar(95)["color"] == "#e8720c"
    assert _bar(99)["color"] == "#17b45a"
    assert _bar(100)["height"] == 300
    assert _bar(95)["height"] < _bar(99)["height"] < 300
