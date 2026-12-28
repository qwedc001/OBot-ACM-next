"""Verify public fun commands through native QQ matchers and delivery."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import nonebot
from nonebot.adapters.qq import Bot
from nonebot.adapters.qq.config import BotInfo
from nonebot.adapters.qq.event import C2CMessageCreateEvent, GroupAtMessageCreateEvent
from nonebot.message import handle_event


async def check_fun(services, request, separator, root):
    services.fun.rng.seed(100)
    assert "第1个" in await request("/选择茶还是咖啡", "member")
    assert "个更好" in await request("!选择 茶, 水， 咖啡", "private")
    assert "非空选项" in await request("/选择茶,,水", "private")
    assert "非空选项" in await request("/选择茶还是", "private")
    assert "500" in await request("/选择茶," + "水" * 500, "member")
    assert "[Random Shuffle]" in await request('/打乱 "茶 coffee"', "member")
    assert "[Random Shuffle]" in await request("/shuffle 文本", "private")
    assert "500" in await request("/shuffle " + "x" * 501, "private")
    assert "[Rand Number] -7" in await request(f"!fun{separator}rand int -7 -7", "member")
    assert "[Rand Number] 0" in await request("/rand num 0 0", "private")
    assert "参数过大" in await request("/rand num 0 1000000001", "private")
    assert "[1, 500]" in await request("/rand seq 501", "member")
    assert "[1]" in await request("/rand seq 1", "private")
    sequence = await request("/rand seq 500", "private", chunks=2)
    assert sorted(json.loads(sequence.removeprefix("[Rand Sequence]\n\n"))) == list(range(1, 501))
    for name, response in (("活着吗", "你猜捏"), ("似了吗", "？"), ("死了吗", "？？？")):
        assert (await request("/" + name, "private")).strip() == response
    assert "权限不足" in await request("/ping", "admin")
    assert "没有找到" in await request("/help text ping", "member")
    assert "/rand cf" in await request("/help text rand", "member")
    assert "/rand atc" in await request("/rand", "private")

    services.cards.colors = root / "colors"
    services.cards.colors.mkdir()
    (services.cards.colors / "nippon_traditional.json").write_text(
        json.dumps([{"id": "sample", "name": "测试", "color": "#ff0000"}]), encoding="utf-8"
    )
    services.cards.dishes = root / "recipes"
    services.cards.dishes.mkdir()
    (services.cards.dishes / "番茄汤.md").write_text("# 汤\n## 原料\n- 番茄", encoding="utf-8")
    (services.cards.dishes / "番茄面.md").write_text("# 面\n## 原料\n- 面条", encoding="utf-8")
    assert "/rand color" in await request("/help text rand", "private")
    assert "二维码" in await request("/help text 码", "member")
    assert "请输入" in await request("/二维码", "member")
    with patch.object(
        services.clients.renderer, "render_pages", AsyncMock(side_effect=ImportError)
    ) as render:
        for name in ("color", "rand color", "色卡", f"fun{separator}color"):
            assert "#FF0000" in await request(f"/{name} jp", "member")
        assert "序号" in await request("/我饿了 番茄", "private")
        assert "面条" in await request("/做菜 番茄 2", "member")
        assert "无法发送" in await request("/qr Hello World", "private")
        assert render.await_args.args[2] == {"text": "Hello World"}
        original = '{"name": "Ada  Z"}\n123'
        assert "无法发送" in await request(f"!fun{separator}qr {original}", "member")
        assert render.await_args.args[2] == {"text": original}

    await check_card_delivery(services, request)
    services.fun.answers = root / "fixture.json"
    assert "<empty>" in await request("/答案之书", "private")
    assert "资源缺失" in await request("/dazs 刷题吗", "member")
    services.fun.answers.write_text('["去试试吧"]', encoding="utf-8")
    assert "去试试吧" in await request("/答案之书 shall we try", "private")

    with (
        patch.object(services.clients.renderer, "render_pages", AsyncMock(side_effect=ImportError)) as draw,
        patch.object(
            services.cf_problem,
            "pick_problem",
            AsyncMock(return_value=(True, "CF题", {"url": "https://example.org/problem"})),
        ) as cf,
        patch.object(
            services.clients.atcoder,
            "pick_problem",
            AsyncMock(
                return_value=dict(
                    index="B", title="Test", contest_id="abc999", difficulty=None, url="https://example.com"
                )
            ),
        ) as atc,
    ):
        for tag, args, rating, newer in (
            ("all", "", None, False),
            ("dp", " new", None, True),
            ("dp", " 1400-1600 new", "1400-1600", True),
            ("binary search", " 1700", "1700", False),
        ):
            assert "CF题" in await request(f'/rand cf "{tag}"{args}', "private")
            cf.assert_awaited_with(tag=tag, rating_range=rating, newer_only=newer)
            assert draw.await_args.args[2] == {"text": "https://example.org/problem"}
        for kind, diff in (("abc", None), ("common", "800"), ("ahc", "800-1200"), ("sp", "-800--500")):
            result = await request(f"/rand atc {kind} {diff or ''}", "member")
            assert "B. Test" in result and "未评定" in result
            atc.assert_awaited_with(kind, diff)
            assert draw.await_args.args[2] == {"text": "https://example.com"}
        for kind in ("abc", "arc", "agc", "ahc", "common", "sp", "all"):
            assert "B. Test" in await request(f"/rand atc 900 {kind.upper()}", "private")
            atc.assert_awaited_with(kind, "900")
        assert "格式有误" in await request("/rand atc 900", "private")
        for invalid in (
            "选择",
            "shuffle",
            "shuffle tea coffee",
            "shuffleattached",
            "rand seq 2 bad",
            "rand num 1 2 seq 3",
            "rand num 1 2 num 3 4",
            "rand int 1 2 num 3 4",
            "rand word atc abc",
            'rand cf " "',
            "rand num 1",
            "rand int 1.1 2",
            "rand num 1_2 3",
            "rand num 1e9 2",
            "rand seq " + "1" * 5000,
            "rand word bad",
            "rand cf",
            "rand cf all new new",
            "rand cf dp bad",
            "rand cf dp 1600 no",
            "rand atc",
            "rand atc invalid",
            "rand atc abc 10 extra",
        ):
            result = await request("/" + invalid, "private")
            assert "指令匹配失败" in result, (invalid, result)
        assert cf.await_count == 4 and atc.await_count == 11 and draw.await_count == 15


async def check_card_delivery(services, request):
    from framework.clients.reply import DeliveryFailed
    from framework.integration.card_replies import send_cards
    from framework.messages import Image, Message
    from framework.services.cards import CardReply
    from patches.qq_upload import install_upload

    install_upload()
    renderer = services.clients.renderer
    with (
        patch.object(renderer, "render_pages", AsyncMock(return_value=[SimpleNamespace(id="page")])) as draw,
        patch.object(renderer.artifacts, "read", AsyncMock(return_value=b"image")),
        patch.object(nonebot.get_adapter("QQ"), "_call_api", AsyncMock(side_effect=TimeoutError)) as upload,
    ):
        for role in ("member", "private"):
            assert "#FF0000" in await request("/color jp", role)
            assert "面条" in await request("/cook 番茄 2", role)
            text = await request("/qr confidential", role)
            assert "无法发送" in text and "confidential" not in text
        assert draw.await_count == upload.await_count == 6
        assert all(call.args[1].endswith("_files") for call in upload.await_args_list)

    # Neither an uncertain first POST nor a later failed page may replay the entire recipe.
    pages = (Message(Image(b"first")), Message(Image(b"second")))
    for steps in ([DeliveryFailed()], [None, DeliveryFailed(definitely_unsent=True)]):
        reply = AsyncMock()
        reply.send.side_effect = steps
        try:
            await send_cards(reply, CardReply("private", pages))
        except DeliveryFailed:
            pass
        else:
            raise AssertionError("lost delivery failure")
        assert reply.send.await_count == len(steps)
        reply.finish.assert_not_called()


async def main():
    separator = sys.argv[1] if len(sys.argv) > 1 else "."
    with tempfile.TemporaryDirectory(prefix="obot-hitokoto-") as temporary:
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
        from framework.clients import hitokoto as module
        from framework.clients.http import UpstreamError
        from framework.config import Settings
        from framework.integration.lifecycle import install_lifecycle
        from framework.migrate import upgrade
        from framework.runtime import configure_services

        catalog.configure_separator(separator)
        services = configure_services(Settings(obot_data_dir=root / "data"))
        install_lifecycle(services)
        for plugin in ("plugins.maintenance", "plugins.help", "plugins.fun"):
            assert nonebot.load_plugin(plugin)
        driver = nonebot.get_driver()
        bot = Bot(driver._adapters["QQ"], "app", BotInfo(id="app", secret="synthetic"))
        calls, counter, clock = [], 0, [10.0]

        async def post(**kwargs):
            calls.append(kwargs)
            return {"id": "reply"}

        async def request(command, role, *, chunks=1):
            nonlocal counter
            counter += 1
            payload = dict(
                id=f"event-{counter}", content=command, to_me=True, timestamp="2026-10-12T00:00:00+08:00"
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
            sent = calls[before:]
            if chunks is None:
                assert sent and all(0 < len(call["content"]) <= 1510 for call in sent)
            else:
                assert len(sent) == chunks, (command, sent)
            assert all(call["msg_type"] == 0 for call in sent)
            return "".join(call["content"] for call in sent)

        upstream = AsyncMock(
            return_value={"hitokoto": "今天也要开心地 AC。", "from": "训练日记", "from_who": None}
        )
        await upgrade()
        await driver._lifespan.startup()
        try:
            with (
                patch.object(Bot, "post_c2c_messages", AsyncMock(side_effect=post)),
                patch.object(Bot, "post_group_messages", AsyncMock(side_effect=post)),
                patch.object(services.clients.http, "get_json", upstream),
                patch.object(module, "monotonic", lambda: clock[0]),
            ):
                for role in ("private", "member", "admin", "owner"):
                    for name in (
                        f"fun{separator}hitokoto",
                        "hitokoto",
                        "一言",
                        "来句",
                        "来一句",
                        "来句话",
                        "来一句话",
                    ):
                        reply = await request("/" + name, role)
                        assert "[Hitokoto]\n今天也要开心地 AC。\nBy 「训练日记」" in reply
                        assert ("<@user>" in reply) == (role != "private")
                    help_text = await request("/help text", role, chunks=None)
                    assert f"/fun{separator}hitokoto" in help_text
                    assert f"/maintenance{separator}whoami" in help_text
                    assert f"/maintenance{separator}ping" not in help_text
                    directory = await request("/help text fun", role, chunks=None)
                    assert "趣味工具" in directory and "示例：/hitokoto" in directory
                    detail = await request("/help text 一言", role)
                    assert "来一句话" in detail
                    for entry in ("/fun", "!fun", "/maintenance", "/maintainence"):
                        assert "指令匹配失败" in await request(entry, role)
                for alias in ("word", "hitokoto", "sentence"):
                    assert "[Hitokoto]" in await request("/rand " + alias, "member")
                assert upstream.await_count == 1
                await check_fun(services, request, separator, root)
                clock[0] += 3
                upstream.side_effect = UpstreamError("private upstream detail")
                assert "一言暂时无法获取" in await request("/hitokoto", "private")
                upstream.side_effect = None
                assert "今天也要开心地 AC。" in await request("/hitokoto", "private")
                assert services.telemetry.counts.get("failed", 0) == 0
                print(
                    json.dumps(
                        {
                            "ok": True,
                            "everyone": True,
                            "aliases": True,
                            "shared_help": True,
                            "fun": True,
                            "failure_and_recovery": True,
                        }
                    )
                )
        finally:
            await driver._lifespan.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
