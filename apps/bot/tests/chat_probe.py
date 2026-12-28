"""Run the ordinary and addressed QQ event paths through native matchers."""

import asyncio
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import nonebot
from nonebot.adapters.qq import Bot
from nonebot.adapters.qq.config import BotInfo
from nonebot.adapters.qq.event import GroupAtMessageCreateEvent, GroupMessageCreateEvent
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
        assert nonebot.load_plugin("plugins.help") and nonebot.load_plugin("plugins.chat")
        driver = nonebot.get_driver()
        bot = Bot(driver._adapters["QQ"], "app", BotInfo(id="app", secret="synthetic"))
        post = AsyncMock(return_value={"id": "reply"})
        counter = 0

        def message(text, user, group, number, public, robot=False, **extra):
            event_type = GroupMessageCreateEvent if public else GroupAtMessageCreateEvent
            return event_type.model_validate(
                dict(
                    id=f"request-{number}",
                    content=text,
                    timestamp="2026-10-12T00:00:00+08:00",
                    author=dict(id=user, member_openid=user, member_role="member", bot=robot),
                    group_id=group,
                    group_openid=group,
                    **extra,
                )
            )

        async def request(text, user="a", *, group="g", public=False, silent=False, robot=False):
            nonlocal counter
            counter += 1
            event = message(text, user, group, counter, public, robot)
            before = post.await_count
            await handle_event(bot, event)
            assert post.await_count == before + (0 if silent else 1), (text, before, post.await_count)
            return "" if silent else post.await_args.kwargs["content"]

        await upgrade()
        await driver._lifespan.startup()
        try:
            with patch.object(Bot, "post_group_messages", post):
                for user in ("a", "b", "c"):
                    for text in ("!effect", "/kill"):
                        await request(text, user, public=True, silent=True)
                await request("晚安", public=True, silent=True)
                await request("谢谢", robot=True, silent=True)
                await request("/effect", robot=True, silent=True)
                await request("!unknown", "app", silent=True)
                await request("谢谢", "app", public=True, silent=True)
                assert "我是 O 宝。" in await request("你是谁")
                await request("你是谁", silent=True)
                assert await request("", group="empty")
                assert "指令匹配失败" in await request("!unknown")
                assert "指令匹配失败" in await request("/sleep bad")
                assert "文字互动" in await request("/help text fun.mc")
                assert "创造" in await request("!gamemode 1")
                assert "MC-Effect" in await request("/effect")
                assert "MC-Effect" in await request("/effect now")
                assert "已清除" in await request("/effect clear")
                assert "风筝" in await request("/kill")
                assert "旁观者" in await request("/gamemode 6")
                assert "不能" in await request("/effect")
                assert "生存" in await request("/gamemode default")
                await request("我是 O 宝。", public=True)
                await request("我是 O 宝。", public=True, silent=True)
                await request("没有被点名", "a", public=True, silent=True)
                await request("没有被点名", "b", public=True, silent=True)
                await request("没有被点名", "c", public=True)
                # Neither a concurrent burst nor duplicate native event types
                # can run the same operation more than once.
                before = post.await_count
                await asyncio.gather(
                    *(
                        handle_event(bot, message("并发复读", str(n % 3), group, n, True))
                        for n in range(6)
                        for group in ("left", "right")
                    )
                )
                replies = [call.kwargs["group_openid"] for call in post.await_args_list[before:]]
                assert sorted(replies) == ["left", "right"]
                before = post.await_count
                await handle_event(bot, message("/effect", "a", "dual", 1, True))
                await asyncio.gather(
                    *(
                        handle_event(bot, message("/effect", "a", "dual", 1, public, to_me=True))
                        for public in (True, False)
                    )
                )
                assert post.await_count == before + 1

                for order in ((True, False), (False, True)):
                    room = f"twice-{order[0]}"
                    await request("复读测试", "a", group=room, public=True, silent=True)
                    await request("复读测试", "b", group=room, public=True, silent=True)
                    before = post.await_count
                    for public in order:
                        await handle_event(bot, message("复读测试", "c", room, 101, public, to_me=not public))
                    assert post.await_count == before + 1
                # A stripped or missing URL is still an attachment, not an empty greeting.
                for i, attachment in enumerate(
                    ({"content_type": "image/png"}, {"content_type": "image/png", "url": ""})
                ):
                    group = f"empty-attachment-{i}"
                    before = post.await_count
                    await handle_event(bot, message("", "a", group, 201, False, attachments=[attachment]))
                    assert post.await_count == before
                    assert "我是 O 宝。" in await request("你是谁", group=group)

                with patch.object(services.mc.rng, "random", return_value=0):
                    assert "晚安" in await request("睡觉去了", group="bed")
                    assert "睡着" in await request("/sleep mc", group="bed")
                    assert len(services.mc.sleeping) == 1
                    assert "晚安" in await request("/sleep joking", group="more")
                    assert len(services.mc.sleeping) == 2
                    started, release = asyncio.Event(), asyncio.Event()

                    async def delayed_refusal(**kwargs):
                        started.set()
                        await release.wait()
                        raise RuntimeError("synthetic refusal")

                    post.side_effect = delayed_refusal
                    pending = asyncio.create_task(request("/sleep", group="failed"))
                    try:
                        await asyncio.wait_for(started.wait(), 5)
                        assert len(services.mc.sleeping) == 3
                        assert (
                            sum(
                                bool(services.mc.scheduler.get_job(job_id))
                                for job_id in services.mc.sleeping.values()
                            )
                            == 2
                        )
                    finally:
                        release.set()
                        await pending
                    assert len(services.mc.sleeping) == 2
                    post.side_effect = None
                assert services.telemetry.counts.get("failed", 0) == 0
                print("chat ok")
        finally:
            await driver._lifespan.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
