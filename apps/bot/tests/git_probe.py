"""Native matcher dispatch for public info and superuser-only operations."""

import asyncio
import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import nonebot
from nonebot.adapters.qq import Bot
from nonebot.adapters.qq.config import BotInfo
from nonebot.adapters.qq.event import C2CMessageCreateEvent, GroupAtMessageCreateEvent
from nonebot.message import handle_event


async def main():
    with tempfile.TemporaryDirectory(prefix="obot-git-test-") as directory:
        root = Path(directory)
        env = root / "empty.env"
        env.write_text("")
        nonebot.init(
            _env_file=env,
            driver="~fastapi+~httpx+~websockets",
            qq_bots=[],
            command_start={"/", "!"},
            superusers={"operator"},
            log_level="ERROR",
        )
        from framework.clients.updater import SupervisorUnavailable
        from framework.config import Settings
        from framework.integration.lifecycle import install_lifecycle
        from framework.integration.platforms import get_platform
        from framework.migrate import upgrade
        from framework.runtime import configure_services

        services = configure_services(Settings(obot_data_dir=root / "data"))
        install_lifecycle(services)
        for plugin in ("plugins.git", "plugins.maintenance", "plugins.help", "plugins.info"):
            assert nonebot.load_plugin(plugin)
        driver = nonebot.get_driver()
        bot = Bot(driver._adapters["QQ"], "app", BotInfo(id="app", secret="synthetic"))
        calls, actions = [], []
        counter = 0

        async def post(**values):
            calls.append(values)
            return {"id": "reply"}

        async def updater(action, **values):
            actions.append((action, values))
            if action in {"update", "restart", "test", "restore"}:
                expected = "准备重启当前版本" if action == "restart" else "准备更新"
                assert expected in calls[-1]["content"], "ACK must precede process stop"
                assert values["target"]["reply_id"].startswith("event-")
                assert values["target"]["reply_sequence"] == 2
                return "operation"
            if action == "status":
                return {
                    "running": True,
                    "commit": "a" * 40,
                    "operation": {"id": "old", "outcome": "rolled_back", "log": "synthetic failure"},
                }
            return "commit or log"

        async def send(command, *, group=False, user="operator", role="member"):
            nonlocal counter
            counter += 1
            payload = dict(
                id=f"event-{counter}", content=command, to_me=True, timestamp="2026-10-17T00:00:00+08:00"
            )
            if group:
                payload.update(
                    group_id="group",
                    group_openid="group",
                    author=dict(id=user, member_openid=user, member_role=role, bot=False),
                )
                event = GroupAtMessageCreateEvent.model_validate(payload)
            else:
                payload["author"] = dict(id=user, user_openid=user)
                event = C2CMessageCreateEvent.model_validate(payload)
            before = len(calls)
            await handle_event(bot, event)
            return calls[before:]

        async def content(command, **options):
            return "".join(item["content"] for item in await send(command, **options))

        await upgrade()
        await driver._lifespan.startup()
        try:
            with (
                patch.object(Bot, "post_c2c_messages", AsyncMock(side_effect=post)),
                patch.object(Bot, "post_group_messages", AsyncMock(side_effect=post)),
                patch.object(services.clients.updater, "request", AsyncMock(side_effect=updater)),
                patch.object(services.clients.reply, "supports", return_value=False),
            ):
                for group, role in ((False, "member"), (True, "admin"), (True, "owner")):
                    options = dict(group=group, role=role, user="ordinary")
                    identity = await content("/whoami", **options)
                    assert "外部身份" in identity and "场景" in identity
                    for name in ("我的ID", "my_id", "对话场景ID", "chat_scene_id"):
                        assert await content("/" + name, **options) == identity
                    for name in ("about", "api", "关于", "版本", "info.about"):
                        info = await content("/" + name, **options)
                        assert "公开指令" in info and "OBot" in info and "git" not in info
                    for name in ("uptime", "alive", "info.uptime"):
                        assert "暂未配置" in await content("/" + name, **options)
                    assert "指令匹配失败" in await content("/uptime https://example.org", **options)
                    assert "暂未配置" in await content("!alive", **options)
                    assert "/info.uptime" in await content("!help text info", **options)
                    assert "权限不足" in await content("!git upd", **options)
                    for name in ("help", "instruction", "instructions"):
                        help_text = await content("/" + name + " text", **options)
                        assert "/info.uptime" in help_text and "/info.about" in help_text
                        assert "/maintenance.whoami" in help_text
                        assert all(
                            cmd not in help_text
                            for cmd in ("whoisthis", "/restart", "/git", "/update", ".status")
                        )
                    for command in (
                        "/ping",
                        "/status",
                        "/whoisthis",
                        "/git",
                        "/git pull",
                        "/git status",
                        "/update",
                        "/git restart",
                        "/restart",
                        "/重启",
                        "/reboot",
                        "/去死",
                        "/git upd",
                        "/update test codex/feature",
                        "/update restore",
                    ):
                        responses = await send(command, group=group, role=role, user="ordinary")
                        assert len(responses) == 1 and "权限不足" in responses[0]["content"]
                assert not actions
                full_help = await content("/help text")
                assert (
                    "/restart" in full_help
                    and "/maintenance.status" in full_help
                    and "whoisthis" in full_help
                )
                assert "排队" in await content("/status")
                assert "git" not in await content("/about")
                for group in (False, True):
                    for command in (
                        "/git",
                        "/git status",
                        "/git fetch",
                        "/git log",
                        "/git plog",
                        "/git pull",
                        "/update",
                        "/update test codex/feature",
                        "/update restore",
                        "/git restart",
                    ):
                        responses = await send(command, group=group)
                        assert responses, command
                        assert all("处理失败" not in (value.get("content") or "") for value in responses), (
                            command
                        )
                    assert await send("/git pull unexpected", group=group)
                assert [action for action, _ in actions].count("update") == 4
                assert [action for action, _ in actions].count("restart") == 2
                assert [values["branch"] for action, values in actions if action == "test"] == [
                    "codex/feature"
                ] * 2
                assert [action for action, _ in actions].count("restore") == 2
                for command, expected in (
                    ("/restart", "restart"),
                    ("/reboot", "restart"),
                    ("/重启", "restart"),
                    ("/去死", "restart"),
                    ("!reboot", "restart"),
                    ("/git commit", "status"),
                    ("/git check", "fetch"),
                    ("/git chk", "fetch"),
                    ("/git update", "update"),
                    ("/git upd", "update"),
                    ("/git pull_log", "status"),
                    ("/git last_log", "status"),
                ):
                    before = len(actions)
                    assert await send(command)
                    assert len(actions) == before + 1 and actions[-1][0] == expected, command
                before = len(actions)
                for command in (
                    "/update test",
                    "/update test a b",
                    "/update restore extra",
                    "/restart extra",
                    "/git pull module",
                    "/git stash",
                    "/git plugin",
                    "/git submodule",
                    "/git upd restart",
                    "/git pull upd",
                    "/git restart restart",
                    "/update restore restore",
                    "/update test codex/one test codex/two",
                    "!git pull fetch",
                    "/git status pull",
                    "!update restore test codex/abc",
                    "/update test codex/abc restore",
                    "/restart reboot",
                    "/重启now",
                    "/gitstatus",
                ):
                    assert "指令匹配失败" in await content(command), command
                assert len(actions) == before
                with patch.object(get_platform(bot), "send_target", side_effect=NotImplementedError):
                    assert "已取消请求" in await content("/restart")
                assert len(actions) == before
                with patch.object(
                    services.clients.updater,
                    "request",
                    side_effect=SupervisorUnavailable("未配置更新守护进程。"),
                ):
                    assert "未配置更新守护进程" in await content("/restart")
                assert services.telemetry.counts.get("failed", 0) == 0
            print(json.dumps({"ok": True}))
        finally:
            await driver._lifespan.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
