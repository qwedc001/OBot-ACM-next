"""QQ + Alconna end-to-end probe with isolated storage, OCR and transport."""

import asyncio
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import nonebot
from nonebot.adapters.qq import Bot
from nonebot.adapters.qq.bot import _check_reply
from nonebot.adapters.qq.config import BotInfo
from nonebot.adapters.qq.event import C2CMessageCreateEvent
from nonebot.message import handle_event

URL = "https://gchat.qpic.cn/synthetic-score"
IMAGE = dict(url=URL, content_type="image/png")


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
        from framework.clients.http import UpstreamError
        from framework.config import Settings
        from framework.integration.lifecycle import install_lifecycle
        from framework.migrate import upgrade
        from framework.rhythm.sheet import MAX_BYTES
        from framework.runtime import configure_services

        services = configure_services(Settings(obot_data_dir=root / "data"))
        install_lifecycle(services)
        assert nonebot.load_plugin("plugins.help") and nonebot.load_plugin("plugins.rhythm")
        driver = nonebot.get_driver()
        bot = Bot(driver._adapters["QQ"], "app", BotInfo(id="app", secret="synthetic"))
        post = AsyncMock(return_value={"id": "reply"})
        download = AsyncMock(return_value=b"synthetic-sheet")
        scan = AsyncMock(return_value="识别到 50/50 首")

        async def request(command, count=1, **updates):
            before = post.await_count
            event = C2CMessageCreateEvent.model_validate(
                dict(
                    id=f"request-{before}",
                    content=command,
                    to_me=True,
                    timestamp="2026-10-12T00:00:00+08:00",
                    author=dict(id="user", user_openid="user"),
                    **updates,
                )
            )
            await _check_reply(bot, event)
            await handle_event(bot, event)
            replies = [call.kwargs["content"] for call in post.await_args_list[before:]]
            assert len(replies) == count, (command, replies)
            if count == 2:
                assert "正在本地识别" in replies[0]
            return replies[-1]

        await upgrade()
        await driver._lifespan.startup()
        try:
            with (
                patch.object(Bot, "post_c2c_messages", post),
                patch.object(services.clients.http, "download", download),
                patch.object(services.clients.ocr, "read_latin_lines", scan),
                patch.object(services.clients.reply, "supports", return_value=False),
            ):
                assert "Best50" in await request("/help text arcb50")
                for command in ("/arcapk", "!616sb", "/guymygo", "/game.rhythm.version"):
                    assert "暂未配置" in await request(command)
                assert "12.3000" in await request("/arcb50 score 10.1 10000000 PM")
                assert "10.1000" in await request("!game.rhythm.best50 score 10.1 9500000 tl")
                assert "定数须" in await request("/arcb50 score 20 9900000 PM")
                for invalid in (
                    "/arcb50 score 10 9800000 X",
                    "/arcb50 score 10 9800000",
                    "/arcb50 score nan 9800000 PM",
                    "/arcb50 12345",
                    f"/arcb50 {URL}",
                    f"/arcapk {URL}",
                ):
                    assert "指令匹配失败" in await request(invalid), invalid
                assert "同场景" in await request("/arcb50")
                assert "未启用" in await request("/arcb50", attachments=[IMAGE])
                services.clients.ocr.enabled = True
                assert "同场景" in await request("/arcb50", attachments=[{"content_type": "image/png"}])
                download.assert_not_awaited()
                assert "50/50" in await request("/arcb50", 2, attachments=[IMAGE])
                download.assert_awaited_once_with(URL, limit=MAX_BYTES)
                reference = dict(
                    message_type=103,
                    message_scene={"source": "default", "ext": ["ref_msg_idx=ref", "msg_idx=current"]},
                    msg_elements=[
                        dict(
                            content="quoted",
                            msg_idx="ref",
                            attachments=[IMAGE],
                            author={"user_openid": "user"},
                        )
                    ],
                )
                assert "50/50" in await request("/arcb50", 2, **reference)
                reference["message_scene"]["source"] = "ai_search"
                assert "同场景" in await request("/arcb50", **reference)
                reference["message_scene"]["source"] = "default"
                reference["msg_elements"][0]["author"] = {"user_openid": "other"}
                assert "同场景" in await request("/arcb50", **reference)
                assert download.await_count == scan.await_count == 2
                download.side_effect = UpstreamError("private")
                assert "下载失败" in await request("/arcb50", 2, attachments=[IMAGE])
                assert scan.await_count == 2
                assert not services.telemetry.counts.get("failed", 0)
                print("rhythm ok")
        finally:
            await driver._lifespan.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
