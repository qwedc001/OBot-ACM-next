"""Exercise public profile aliases through native NoneBot QQ dispatch."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import nonebot
from nonebot.adapters.qq import Bot
from nonebot.adapters.qq.config import BotInfo
from nonebot.adapters.qq.event import C2CMessageCreateEvent, GroupAtMessageCreateEvent
from nonebot.message import handle_event


async def check_problem_codes(services, request):
    """One selection per command, preserving its exact text when rendering is unavailable."""
    cf = "https://example.org/cf"
    atc = "https://example.org/atc"
    submit = "https://example.org/submit"
    with (
        patch.object(services.clients.renderer, "render_pages", AsyncMock(side_effect=ImportError)) as draw,
        patch.object(
            services.cf_problem, "pick_problem", AsyncMock(return_value=(True, "CF fixture", {"url": cf}))
        ) as choose_cf,
        patch.object(
            services.clients.atcoder,
            "pick_problem",
            AsyncMock(
                return_value={
                    "title": "Sample https://example.org/untrusted",
                    "index": "A",
                    "contest_id": "abc001",
                    "difficulty": 1200,
                    "url": atc,
                }
            ),
        ) as choose_atc,
        patch.object(
            services.cf_binding,
            "start_binding",
            AsyncMock(return_value=(True, "Binding fixture", {"url": submit, "token": "synthetic"})),
        ) as start,
    ):
        for command, expected, url in (
            ("/cf prob dp 1400", "CF fixture", cf),
            ("/atc prob abc", "A. Sample", atc),
            ("/cf bind Demo", "Binding fixture", submit),
        ):
            assert expected in await request(command, "private")
            assert draw.await_args.args[1:] == ("qr", {"text": url})
        assert draw.await_count == 3
        for select in (choose_cf, choose_atc, start):
            select.assert_awaited_once()
        start.return_value = False, "Binding unavailable", None
        assert "Binding unavailable" in await request("/cf bind Demo", "member")
        choose_atc.return_value = None
        assert "未找到" in await request("/atc prob abc", "member")
        assert draw.await_count == 3


async def main():
    separator = sys.argv[1]
    with tempfile.TemporaryDirectory(prefix="obot-profiles-") as temporary:
        root = Path(temporary)
        empty = root / "empty.env"
        empty.write_text("", encoding="utf-8")
        nonebot.init(
            _env_file=empty,
            driver="~fastapi+~httpx+~websockets",
            qq_bots=[],
            command_sep={separator},
            command_start={"/", "!"},
            log_level="ERROR",
        )
        from framework.catalog import catalog
        from framework.clients.reply import DeliveryFailed
        from framework.config import Settings
        from framework.integration.lifecycle import install_lifecycle
        from framework.messages import Message
        from framework.migrate import upgrade
        from framework.runtime import configure_services

        catalog.configure_separator(separator)
        services = configure_services(Settings(obot_data_dir=root / "data"))
        install_lifecycle(services)
        for plugin in (
            "plugins.maintenance",
            "plugins.help",
            "plugins.board",
            "plugins.profiles",
            "plugins.cpfinder",
        ):
            assert nonebot.load_plugin(plugin)
        driver = nonebot.get_driver()
        bot = Bot(driver._adapters["QQ"], "app", BotInfo(id="app", secret="synthetic"))
        calls, counter = [], 0

        async def post(**kwargs):
            calls.append(kwargs)
            return {"id": "reply"}

        async def request(text, role):
            nonlocal counter
            counter += 1
            payload = dict(
                id=f"event-{counter}", content=text, to_me=True, timestamp="2026-10-18T00:00:00+08:00"
            )
            if role == "private":
                payload["author"] = dict(id="user", user_openid="user")
                event = C2CMessageCreateEvent.model_validate(payload)
            else:
                payload.update(
                    group_id="group",
                    group_openid="group",
                    author=dict(id="user", member_openid="user", member_role=role, bot=False),
                )
                event = GroupAtMessageCreateEvent.model_validate(payload)
            before = len(calls)
            await handle_event(bot, event)
            if text == "/help text cp":
                pages = [call["content"] for call in calls[before:]]
                assert pages and all(0 < len(page) <= 1500 for page in pages)
                assert "".join(pages).count("当前可用") == 1
                return "".join(pages)
            assert len(calls) == before + 1, (text, role, calls[before:])
            return calls[-1]["content"]

        async def profile(context, platform, handle, *, image_available):
            assert image_available
            return f"profile:{platform}:{handle}"

        await upgrade()
        await driver._lifespan.startup()
        try:
            with (
                patch.object(Bot, "post_c2c_messages", AsyncMock(side_effect=post)),
                patch.object(Bot, "post_group_messages", AsyncMock(side_effect=post)),
                patch.object(services.profiles, "reply", AsyncMock(side_effect=profile)) as query,
            ):
                for role in ("private", "member", "admin", "owner"):
                    for names, platform, handle in (
                        (("cf", "codeforces"), "codeforces", "example"),
                        (("atc", "atcoder"), "atcoder", "example"),
                        (("nk", "nc", "nowcoder"), "nowcoder", "123456"),
                    ):
                        for name in (f"cp{separator}{names[0]}", *names):
                            for action in ("user", "identity", "id", "card", "info"):
                                result = await request(f"/{name} {action} {handle}", role)
                                assert f"profile:{platform}:{handle}" in result
                        for suffix in ("", " user", " unknown example", " user example extra"):
                            before = query.await_count
                            assert "用法" in await request(f"/{names[0]}{suffix}", role)
                            assert query.await_count == before
                    help_text = await request("/help text cp", role)
                    for name in ("cf", "atc", "nk"):
                        assert f"/cp{separator}{name}" in help_text
                    detail = await request("/help text cf", role)
                    assert "示例：/cf user tourist" in detail
                    assert "board" not in detail
                    for invocation in ("/cf", "!cf", "/codeforces", f"/cp{separator}cf"):
                        for suffix in (" inf", " user", " user example extra"):
                            before = query.await_count
                            failure = await request(invocation + suffix, role)
                            assert f"指令匹配失败 {invocation}，请检查指令语法后重试。" in failure
                            assert failure.rstrip().endswith(f"使用 {invocation[0]}help cf 查看可用指令。")
                            assert failure.count("查看可用指令。") == 1
                            if suffix == " inf":
                                assert f"你可能想用：\n{invocation} info <账号标识>" in failure
                                assert "用法：/cf user" not in failure
                            else:
                                assert "用法：/cf user <账号标识>" in failure
                                assert "你可能想用" not in failure
                            assert "example" not in failure and query.await_count == before
                    for typo, suggested in (("identit", "identity"), ("usr", "user"), ("car", "card")):
                        before = query.await_count
                        failure = await request(f"/cf {typo} private-handle", role)
                        assert f"/cf {suggested} <账号标识>" in failure
                        assert "private-handle" not in failure and query.await_count == before
                    unknown = await request("/hel", role)
                    assert "指令匹配失败 /hel，请检查指令语法后重试。" in unknown
                    assert "/help —" in unknown
                    assert unknown.rstrip().endswith("使用 /help 查看可用指令。")
                with (
                    patch.object(services.standings, "codeforces", AsyncMock(return_value="cf-board")) as cf,
                    patch.object(services.standings, "nowcoder", AsyncMock(return_value="nk-board")) as nk,
                    patch.object(
                        services.contests, "listing", AsyncMock(return_value=("list-ok",))
                    ) as listing,
                    patch.object(
                        services.cf_duel, "challenge", AsyncMock(return_value=(True, "paired"))
                    ) as duel,
                    patch.object(services.cpcfinder, "reply", AsyncMock(return_value="xcpc")) as cpc,
                    patch.object(
                        services.cf_binding, "confirm_binding", AsyncMock(return_value=(True, "bound"))
                    ),
                    patch.object(services.cf_duel, "get_user_ptt", AsyncMock(return_value=(800, [500, 800]))),
                    patch.object(
                        services.clients.atcoder, "pick_problem", AsyncMock(return_value=None)
                    ) as atc,
                    patch.object(
                        services.clients.codeforces, "get_user_submissions", AsyncMock(return_value=[])
                    ) as recent,
                ):
                    assert "/cf standing" in await request("/help text cf", "member")
                    assert "/nk standing-name" in await request("/help text nk", "private")
                    send = services.clients.reply.send

                    async def reject_image(message, **kwargs):
                        if isinstance(message, Message):
                            raise DeliveryFailed(status_code=400)
                        return await send(message, **kwargs)

                    with patch.object(services.clients.reply, "send", side_effect=reject_image) as delivery:
                        assert await request("!cf icon", "private") == services.clients.codeforces.logo_url
                        assert delivery.await_count == 2
                    with patch.object(services.clients.reply, "supports", return_value=False):
                        assert await request("/cf logo", "private") == services.clients.codeforces.logo_url
                    binding = await request("/cf bind", "member")
                    assert "潜力值：800" in binding and "对战数：2" in binding
                    for action in ("status", "stand", "standing", "standings"):
                        assert "cf-board" in await request(f"/cf {action} tourist 2057", "member")
                        cf.assert_awaited_with("tourist", "2057")
                    for invalid in ("/cf stand tourist", "/cf stand user 1 extra"):
                        assert "指令匹配失败" in await request(invalid, "private")
                    assert cf.await_count == 4
                    with patch.object(services.cf_binding, "unbind", AsyncMock()) as unbind:
                        for invalid in ("/cf standing Alice 2057 unbind", "/cf duel finish giveup"):
                            assert "指令匹配失败" in await request(invalid, "member")
                        unbind.assert_not_awaited()
                        assert cf.await_count == 4
                    assert "nk-board" in await request('/nc stand Alice "Camp A"', "member")
                    nk.assert_awaited_with("Alice", "Camp A")
                    assert "nk-board" in await request('/nk standing-name 123 "Camp A"', "private")
                    nk.assert_awaited_with("123", "Camp A", by_name=True)
                    assert "nk-board" in await request("/nk standing 123", "private")
                    nk.assert_awaited_with("123", None)
                    for source in ("cf", "atc", "nk"):
                        for action in ("contest", "contests"):
                            assert "list-ok" in await request(f"/{source} {action}", "member")
                            assert listing.await_args.kwargs["source"] == source
                    for command in ("start dp 1600-1800 new", "challenge 1600-1800 dp new"):
                        assert "paired" in await request("/cf duel " + command, "member")
                        assert duel.await_args.args[1:] == ("1600-1800", "dp")
                        assert duel.await_args.kwargs == {"newer_only": True}
                    assert "重复" in await request("/cf duel start dp new new", "member")
                    assert duel.await_count == 2
                    for kind in ("abc", "arc", "agc", "common", "sp", "ahc", "all"):
                        assert "未找到" in await request(f"/atc prob {kind} 900", "member")
                        atc.assert_awaited_with(kind, "900")
                        assert "未找到" in await request(f"/atc prob 900 {kind}", "member")
                        atc.assert_awaited_with(kind, "900")
                    assert "未提交" in await request("/cf recent tourist 99", "member")
                    recent.assert_awaited_once_with("tourist", count=99)
                    for number in ("0", "100", "1.5", "-1"):
                        assert "1–99" in await request("/cf recent tourist " + number, "member")
                    assert recent.await_count == 1
                    for alias in (
                        "cpcfind",
                        "xcpcfind",
                        "cpcfd",
                        "xcpcfd",
                        "acm",
                        "icpc",
                        "ccpc",
                        "大学生程序设计竞赛",
                    ):
                        assert "xcpc" in await request(f"/{alias} Alice University", "member")
                        assert cpc.await_args.args[1:] == ("Alice", "University")
                    assert "指令匹配失败" in await request("/cpc Alice school test", "member")
                    assert cpc.await_count == 8
                    assert "xcpc" in await request('/cpc Alice "school test"', "member")
                    assert cpc.await_args.args[1:] == ("Alice", "school test")
                    assert "xcpc" in await request('/cpc team "school test"', "member")
                    assert cpc.await_args.kwargs["mode"] == "team"
                await check_problem_codes(services, request)
                assert services.telemetry.counts.get("failed", 0) == 0
                print(json.dumps({"ok": True, "everyone": True, "aliases": True, "help": True}))
        finally:
            await driver._lifespan.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
