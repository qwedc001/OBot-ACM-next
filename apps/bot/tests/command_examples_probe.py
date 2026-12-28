"""Exercise real matchers up to the plugin boundary, with no business side effects."""

import asyncio
import json
import re
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

import nonebot
from arclet.alconna import Subcommand
from nonebot.adapters.qq import Bot
from nonebot.adapters.qq.config import BotInfo
from nonebot.adapters.qq.event import (
    C2CMessageCreateEvent,
    GroupAtMessageCreateEvent,
    GroupMessageCreateEvent,
)
from nonebot.exception import FinishedException
from nonebot.matcher import current_matcher, matchers
from nonebot.message import handle_event

# Valid syntax without publishing temporary credentials or advertising management
# actions to members who can only query the board.
BOARD_ARGUMENTS = {
    "bind": "demo",
    "confirm": "demo",
    "unbind": "demo",
    "verdict": "WA demo",
    "history": "2026-01-01 demo",
    "user id": "42 demo",
    "user name": '"Alice Smith" demo',
}


GUIDE_COMMAND = re.compile(r"`(/[^`\n]+)`")


def mainline_invocations(guide):
    """Only unmarked names in the two command columns are promised on 0.17."""
    _, heading, table = guide.partition("## 按模块查找")
    assert heading, "Missing compatibility table"
    for row in table.splitlines():
        if not row.startswith("| `/") or "†" in row:
            continue
        for column in row.split(" | ")[:2]:
            for invocation in GUIDE_COMMAND.findall(column.partition("迁移版")[0]):
                yield re.split(r" [<\[]", invocation, maxsplit=1)[0]


def actions(command, parent=""):
    for child in command.options:
        if not isinstance(child, Subcommand):
            continue
        path = parent + child.name
        if any(isinstance(node, Subcommand) for node in child.options):
            yield from actions(child, path + " ")
        else:
            yield path, sorted(parent + alias for alias in child.aliases if alias != child.name)


async def verify(root):
    env = root / "empty.env"
    env.touch()
    nonebot.init(
        _env_file=env,
        driver="~fastapi+~httpx+~websockets",
        qq_bots=[],
        superusers={"operator"},
        command_start={"/", "!", "!!"},
        command_sep={":"},
        log_level="ERROR",
    )
    from framework.catalog import catalog
    from framework.config import Settings
    from framework.contracts import Role, SceneKind
    from framework.integration.command_context import _SPEC
    from framework.integration.lifecycle import install_lifecycle
    from framework.migrate import upgrade
    from framework.runtime import configure_services

    catalog.configure_separator(":")
    services = configure_services(Settings(obot_data_dir=root / "data"))
    install_lifecycle(services)
    for module in sorted((Path(__file__).resolve().parents[1] / "plugins").glob("*.py")):
        if not module.stem.startswith("_"):
            assert nonebot.load_plugin(f"plugins.{module.stem}"), module.stem
    driver = nonebot.get_driver()
    bot = Bot(driver._adapters["QQ"], "app", BotInfo(id="app", secret="synthetic"))
    calls, cases, commands = [], [], {}

    def intercept(handler):
        async def record(**kwargs):
            spec = current_matcher.get().state.get(_SPEC)
            args = {
                k: v
                for k, v in kwargs.items()
                if k not in {"event", "bot", "context", "services", "reply", "state"}
            }
            calls.append((spec.id if spec else None, handler.__name__, args))
            raise FinishedException

        return record

    # Keep native dependency injection, assign predicates, authorization, the
    # argument-error handler and matcher priorities. Never invoke an operation.
    for group in matchers.values():
        for matcher in group:
            if spec := matcher._default_state.get(_SPEC):
                assert spec.id not in commands
                commands[spec.id] = matcher.command()
            for index, handler in enumerate(matcher.handlers):
                if handler.call.__module__.startswith("plugins."):
                    matcher.handlers[index] = replace(handler, call=intercept(handler.call))
    assert set(commands) == {spec.id for spec in catalog.commands}
    await upgrade()
    await driver._lifespan.startup()
    services.clients.reply.send = send = AsyncMock()
    services.clients.reply.send_to = AsyncMock(side_effect=AssertionError("unexpected active delivery"))

    async def dispatch(text, expected, *, role=None, user="member", ordinary=False, error=None):
        calls.clear()
        send.reset_mock()
        payload = dict(
            id=f"case-{len(cases)}", content=text, to_me=not ordinary, timestamp="2026-10-01T00:00:00+08:00"
        )
        if role:
            payload.update(
                group_id="g",
                group_openid="g",
                author=dict(id=user, member_openid=user, member_role=role, bot=False),
            )
            event = (GroupMessageCreateEvent if ordinary else GroupAtMessageCreateEvent).model_validate(
                payload
            )
            event.to_me = not ordinary
        else:
            payload["author"] = dict(id=user, user_openid=user)
            event = C2CMessageCreateEvent.model_validate(payload)
        await handle_event(bot, event)
        detail = (text, expected, calls, send.await_args_list)
        if expected is None:
            assert not calls, detail
            if error:
                assert send.await_count == 1 and error in send.await_args.args[0], detail
            else:
                send.assert_not_awaited()
        else:
            assert len(calls) == 1 and calls[0][0] == expected, detail
            send.assert_not_awaited()
        cases.append((text, role or "private", calls[0] if calls else error))
        return calls[0] if calls else None

    try:
        guide = (Path(__file__).resolve().parents[3] / "docs" / "command-compatibility.md").read_text(
            encoding="utf-8"
        )
        documented = GUIDE_COMMAND.findall(guide)
        registered = set()
        heads = {example.split()[0] for example in documented}
        examples_seen = 0
        for spec in catalog.commands:
            scene = (
                "admin"
                if spec.permission == Role.GROUP_ADMIN
                else ("member" if SceneKind.C2C not in spec.scopes else None)
            )
            user = "operator" if spec.permission == Role.SUPERUSER else "member"
            names = {"/" + key for key in spec.invocation_names()}
            assert names <= heads, spec.id
            registered.update(names)
            name = spec.preferred_name(catalog.separator)
            examples = spec.help_item(catalog.separator, "/")["examples"]
            if spec.id == "dashboard.verify":
                examples = ["/dashboard-verify synthetic"]
            assert examples, spec.id
            examples_seen += len(spec.examples)

            async def run(text, spec=spec, scene=scene, user=user):
                return await dispatch(text, spec.id, role=scene, user=user)

            for example in examples:
                await run(example)
            # Compare the selected handler and injected business arguments,
            # including aliases that inject an action before the user input.
            tail = examples[0].removeprefix("/" + name).lstrip()
            shortcuts = dict(spec.alias_arguments)
            for alias in spec.invocation_names(catalog.separator):
                path = " ".join(shortcuts.get(alias, ()))
                suffix = (
                    tail if not path else BOARD_ARGUMENTS.get(path, "id 42 demo" if path == "user" else "")
                )
                standard = " ".join(filter(None, ("/" + name, path, suffix)))
                variant = " ".join(filter(None, ("!!" + alias, suffix)))
                assert await run(standard) == await run(variant), (standard, variant)
            for path, aliases in actions(commands[spec.id]):
                for spelling in (path, *aliases):
                    label = "/" + spec.preferred_name() + " " + spelling
                    registered.add(label)
                    assert any(line == label or line.startswith(label + " ") for line in documented), label
                base = "/" + name + " " + path
                sample = next((item for item in examples if item.startswith(base + " ")), base)
                tail = sample[len(base) :].strip()
                if spec.id == "cp.board":
                    tail = BOARD_ARGUMENTS.get(path, tail)
                primary = await run((base + " " + tail).strip())
                for alias in aliases:
                    assert primary == await run(f"!{name} {alias} {tail}".strip()), (name, alias)
        unavailable = set(mainline_invocations(guide)) - registered
        assert not unavailable, f"Mark migration-only spellings in the guide: {sorted(unavailable)}"
        for text in ("/git pull", "!update restore", "/审核来只", "/ping", "/debug markdown"):
            await dispatch(text, None, role="admin", error="权限不足")
            await dispatch(text, None, user="operator", role="member", ordinary=True)
        for text in ("/git pull extra", "/update restore extra", "/board unbind", "/审核来只 extra"):
            await dispatch(text, None, user="operator", error="指令匹配失败")
        # A required or optional value is allowed to look like an action.
        # A second pass over raw words could run the opposite operation.
        assert await dispatch("/board push on off", "cp.board") == (
            "cp.board",
            "handle_board_push_on",
            {"name": "off"},
        )
        assert await dispatch("/update test restore", "git.update", user="operator") == (
            "git.update",
            "handle_update_test",
            {"branch": "restore"},
        )
        await dispatch("!!评论来只PrivateText", None, error="指令匹配失败 !!评论来只")
        assert "PrivateText" not in send.await_args.args[0]
        services.clients.reply.send_to.assert_not_awaited()
        assert not services.telemetry.counts.get("failed", 0)
        if "--details" in sys.argv:
            print(json.dumps(cases, ensure_ascii=False, default=str))
        print(json.dumps({"commands": len(commands), "examples": examples_seen, "events": len(cases)}))
    finally:
        await driver._lifespan.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="obot-command-examples-") as directory:
        asyncio.run(verify(Path(directory)))
