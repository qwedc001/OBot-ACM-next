"""Real NoneBot dispatch with synthetic QQ groups and text-only delivery."""

import asyncio
import tempfile
from itertools import count
from pathlib import Path
from unittest.mock import AsyncMock, patch

import nonebot
from nonebot.adapters.qq import Bot
from nonebot.adapters.qq.config import BotInfo
from nonebot.adapters.qq.event import GroupAtMessageCreateEvent
from nonebot.message import handle_event


async def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        empty = root / "empty.env"
        empty.touch()
        nonebot.init(
            _env_file=empty,
            driver="~fastapi+~httpx+~websockets",
            qq_bots=[],
            command_start={"/", "!"},
            log_level="ERROR",
        )
        from framework.config import Settings
        from framework.integration.lifecycle import install_lifecycle
        from framework.migrate import upgrade
        from framework.runtime import configure_services

        services = configure_services(Settings(obot_data_dir=root / "data"))
        install_lifecycle(services)
        assert nonebot.load_plugin("plugins.help") and nonebot.load_plugin("plugins.games")
        driver = nonebot.get_driver()
        bot = Bot(driver._adapters["QQ"], "app", BotInfo(id="app", secret="synthetic"))
        post = AsyncMock(return_value={"id": "reply"})

        request_ids = count()

        async def request(command, group="g", member="a"):
            event_id = f"request-{next(request_ids)}"
            event = GroupAtMessageCreateEvent.model_validate(
                dict(
                    id=event_id,
                    content=command,
                    to_me=True,
                    timestamp="2026-10-12T00:00:00+08:00",
                    author=dict(id=member, member_openid=member, member_role="member", bot=False),
                    group_id=group,
                    group_openid=group,
                )
            )
            await handle_event(bot, event)
            responses = [c.kwargs["content"] for c in post.await_args_list if c.kwargs["msg_id"] == event_id]
            assert len(responses) == 1, command
            return responses[0]

        async def verify_turn_order(first, second, game):
            blocked, queued, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
            delivery = services.games.delivery

            async def delay(**kwargs):
                if not blocked.is_set():
                    blocked.set()
                    await release.wait()
                return {"id": "reply"}

            def observe(ctx, key):
                if key == game and blocked.is_set():
                    queued.set()
                return delivery(ctx, key)

            with patch.object(services.games, "delivery", side_effect=observe):
                post.side_effect = delay
                pending = asyncio.create_task(request(first))
                try:
                    await asyncio.wait_for(blocked.wait(), 3)
                    following = asyncio.create_task(request(second, member="b"))
                    await asyncio.wait_for(queued.wait(), 3)
                    assert not following.done()
                    # A different group must remain responsive even for the same game.
                    await asyncio.wait_for(request(second, group="elsewhere"), 3)
                    assert not following.done()
                finally:
                    release.set()
                    post.side_effect = None
                    await pending
                await asyncio.wait_for(following, 3)

        await upgrade()
        await driver._lifespan.startup()
        try:
            with (
                patch.object(Bot, "post_group_messages", post),
                patch.object(services.clients.reply, "supports", return_value=False),
            ):
                assert "方块花圃" in await request("/help text game")
                assert "开始" in await request("!猜数字")
                assert "已经开始" in await request("/game.interval", member="b")
                assert "没有进行" in await request("/guess 100", "other")
                assert "本次不计数" in await request("/区间猜数字 0")
                assert "1A2B 开始" in await request("/1a2b")
                assert "已经开始" in await request("/ab")
                assert "游戏终止" in await request("/interval 结束")
                assert "没有进行" in await request("/guess finish")
                assert "已经开始" in await request("/1a2b猜数字")
                assert "请输入" in await request("/ab 1")
                assert "游戏终止" in await request("/ab end")
                assert "没有进行" in await request("/tt 0 1")
                assert "宽度" in await request("/tt 15")
                assert "1–16" in await request("/tt 16")
                assert "已经开始" in await request("/方块花圃")
                assert "当前花圃" in await request("/tt cur")
                assert "第 1 步" in await request("/tt 1 1")
                for invalid in (
                    "/ab 1 2",
                    "/ab +1234",
                    "/guess 123 stop",
                    "/tt now undo",
                    "/tt cur map",
                    "/guess stop finish",
                    "/ab 1234 end",
                    "/tt 1 2 stop",
                    "/tt 3 2 1",
                    "/tt -1 1",
                    "/guess 1e2",
                    "/1a2b １２３４",
                ):
                    reply = await request(invalid)
                    assert "指令匹配失败" in reply, (invalid, reply)
                assert "扣除 5 分" in await request("/tt back")
                assert "不能连续" in await request("/tt undo")
                assert "游戏结束" in await request("/tt stop")
                assert "没有进行" in await request("/tt map")
                await request("/tt 16")
                await verify_turn_order("/tt stop", "/tt now", "tt")
                await request("/1a2b")
                await verify_turn_order("/1a2b stop", "/1a2b 1234", "1a2b")
                await verify_turn_order("/guess", "/guess stop", "guess")
                assert not services.telemetry.counts.get("failed", 0)
                print("games ok")
        finally:
            await driver._lifespan.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
