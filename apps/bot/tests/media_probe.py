"""Verify real QQ matching, scoped image processing and SDK voice upload with network calls mocked."""

import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import nonebot
from nonebot.adapters.qq import Bot
from nonebot.adapters.qq.config import BotInfo
from nonebot.adapters.qq.event import C2CMessageCreateEvent, GroupAtMessageCreateEvent
from nonebot.message import handle_event


async def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        empty = root / "empty.env"
        empty.touch()
        nonebot.init(_env_file=empty, driver="~fastapi+~httpx+~websockets", qq_bots=[], log_level="ERROR")
        from framework.catalog import CommandSpec
        from framework.config import Settings
        from framework.integration.command_context import Reply
        from framework.integration.commands import template_command
        from framework.integration.lifecycle import install_lifecycle
        from framework.messages import Image
        from framework.migrate import upgrade
        from framework.runtime import configure_services

        services = configure_services(Settings(obot_data_dir=root / "data"))
        install_lifecycle(services)
        assert nonebot.load_plugin("plugins.help") and nonebot.load_plugin("plugins.media")
        probe = template_command(
            CommandSpec("media.sample", "media", "sample", "sample", aliases=("sample",)),
            priority=10,
            block=True,
        )

        @probe.assign("$main")
        async def image(reply: Reply):
            await reply.finish(Image(b"original"))

        driver = nonebot.get_driver()
        bot = Bot(driver._adapters["QQ"], "app", BotInfo(id="app", secret="sample"))
        post = AsyncMock(return_value={"id": "sent"})
        upload = AsyncMock(return_value=SimpleNamespace(file_info="uploaded"))
        counter = 0

        async def send(command, *, group=False, user="user"):
            nonlocal counter
            counter += 1
            payload = dict(
                id=f"event-{counter}", content=command, to_me=True, timestamp="2026-01-01T00:00:00+08:00"
            )
            if group:
                event = GroupAtMessageCreateEvent.model_validate(
                    dict(
                        **payload,
                        group_id="room",
                        group_openid="room",
                        author=dict(id=user, member_openid=user, member_role="member", bot=False),
                    )
                )
            else:
                event = C2CMessageCreateEvent.model_validate(
                    dict(**payload, author=dict(id=user, user_openid=user))
                )
            before = post.await_count
            await handle_event(bot, event)
            assert post.await_count == before + 1, (command, post.await_count, before)
            return post.await_args.kwargs

        await upgrade()
        await driver._lifespan.startup()
        try:
            with (
                patch.object(Bot, "post_c2c_messages", post),
                patch.object(Bot, "post_group_messages", post),
                patch.object(Bot, "post_c2c_files", upload),
                patch.object(Bot, "post_group_files", upload),
                patch.object(services.clients.media, "mirror", AsyncMock(return_value=b"mirrored")),
                patch.object(
                    services.clients.media, "speech", AsyncMock(return_value=b"speech-data")
                ) as speech,
            ):
                assert "/hzys" in (await send("/help text 活字印刷"))["content"]
                assert "次数" in (await send("/transform l 0"))["content"]
                assert "左侧" in (await send("/img_transform l 1"))["content"]
                for user, expected in (("other", b"original"), ("user", b"mirrored"), ("user", b"original")):
                    assert (await send("/sample", user=user))["msg_type"] == 7
                    assert upload.await_args.kwargs["file_data"] == expected
                assert "原图" in (await send("/trans i 1"))["content"]
                for cmd, group in (
                    ("/hzys", False),
                    ("/活字乱刷", True),
                    ("/hzls", True),
                    ("/活字印刷", False),
                ):
                    reply = await send(cmd + " 你 好", group=group)
                    assert reply["msg_type"] == 7 and not reply.get("content")
                    assert upload.await_args.kwargs["file_type"] == 3
                    assert upload.await_args.kwargs["file_data"] == b"speech-data"
                    assert speech.await_args.args[-1] == "你 好"
                speech.reset_mock()
                with patch.object(services.clients.reply, "supports", return_value=False):
                    assert "不支持" in (await send("/hzys hello"))["content"]
                speech.assert_not_awaited()
                upload.side_effect = OSError("private upstream")
                result = await send("/hzys hello")
                assert "语音发送失败" in result["content"] and "private" not in result["content"]
        finally:
            await driver._lifespan.shutdown()
        print("media-ok")


if __name__ == "__main__":
    asyncio.run(main())
