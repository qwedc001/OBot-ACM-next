import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from arclet.alconna import Subcommand

from framework.catalog import CommandCatalog, CommandSpec
from framework.integration.commands import _action_paths

from .conftest import access


def test_all_plugins_examples_and_aliases_reach_one_native_handler():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "tests.command_examples_probe"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        encoding="utf-8",
        timeout=180,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    counts = json.loads(result.stdout.strip().splitlines()[-1])
    assert counts["events"] > counts["examples"] >= counts["commands"] > 0


@pytest.mark.parametrize("reverse", [False, True])
def test_longer_compact_alias_must_take_precedence_in_either_load_order(reverse):
    short = CommandSpec("one", "a", "one", "短", aliases=("评论",), compact_aliases=("评论",), priority=10)
    long = CommandSpec(
        "two", "b", "two", "长", aliases=("评论来只",), compact_aliases=("评论来只",), priority=9
    )
    for priority, block in ((9, True), (9, False), (10, True), (11, True)):
        catalog = CommandCatalog()
        specs = [short, replace(long, priority=priority, block=block)]
        if reverse:
            specs.reverse()
        catalog.register(specs[0])
        if priority == 9 and block:
            catalog.register(specs[1])
        else:
            with pytest.raises(ValueError, match="alias"):
                catalog.register(specs[1])


def test_action_aliases_are_unique_among_siblings_only():
    first = Subcommand("first", alias=("same",))
    second = Subcommand("second", alias=("SAME",))
    with pytest.raises(ValueError, match="action alias"):
        _action_paths([Subcommand("nested", first, second)])
    with pytest.raises(ValueError, match="lowercase"):
        _action_paths([Subcommand("Upper")])
    paths = _action_paths([Subcommand("left", first), Subcommand("right", second)])
    assert paths == {("left",), ("left", "first"), ("right",), ("right", "second")}


async def test_help_model_text_examples_and_shortcuts_share_a_configured_prefix():
    catalog = CommandCatalog()
    catalog.configure_starts({"!"})
    catalog.configure_separator("::")
    spec = CommandSpec(
        "cp.board",
        "cp",
        "board",
        "榜单，参见 /board user 和 https://example.org/board 或 /tmp",
        aliases=("board", "user"),
        example_alias="board",
        alias_arguments=(("user", ("user",)),),
        usage="/board user id <ID>\n/board user name <名称>；/board list",
        examples=('/user name "Mi XeD" demo', "/board list"),
    )
    catalog.register(spec)
    model = await catalog.help_model(access(), "!UsEr")
    command = model["groups"][0]["commands"][0]
    assert command["usage"] == "!board user id <ID>\n!board user name <名称>；!board list"
    assert command["examples"] == ['!board user name "Mi XeD" demo', "!board list"]
    assert command["prefix"] == "!" and "user → !board user" in command["aliases"]
    assert command["name"] == "cp::board"
    assert command["summary"] == "榜单，参见 !board user 和 https://example.org/board 或 /tmp"
    assert command["summary"] in catalog.command_help(spec)
    assert "用法：!board user" in catalog.help_model_text(model)
    assert "!help text" in catalog.help_model_text(model)
    assert spec.to_dict("::")["aliases"] == ["board", "user"]
    assert catalog.match_prefix("  !user") == "!"
    catalog.configure_starts({"!", "!!", "/"})
    assert catalog.match_prefix("!!user") == "!!" and catalog.prefix == "/"


def test_fixed_actions_cannot_hide_behind_the_recommended_alias():
    with pytest.raises(ValueError, match="shortcut"):
        CommandSpec(
            "cp.board",
            "cp",
            "board",
            "榜单",
            aliases=("board",),
            example_alias="board",
            alias_arguments=(("board", ("unbind",)),),
        )


def test_usage_recognizes_inline_declarations_and_preserves_other_slashes():
    spec = CommandSpec(
        "cp.cpc",
        "cp",
        "cpc",
        "战绩",
        aliases=("cpc",),
        example_alias="cpc",
        usage='/cpc <姓名>（例如：/cpc "First Last"）或 /cp.cpc team <名称> /tmp https://example.org/cpc',
    )
    assert spec.display_usage(":", preferred=True, prefix="!") == (
        '!cpc <姓名>（例如：!cpc "First Last"）或 !cpc team <名称> /tmp https://example.org/cpc'
    )
