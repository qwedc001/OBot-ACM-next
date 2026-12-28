"""Exclusions are scoped to a platform, bot, conversation type and destination."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.catalog import CommandSpec
from framework.config import Settings
from framework.contracts import SceneKind, SceneRef
from framework.integration import permissions
from framework.scene_rules import board_push_blocked, scene_denial

GROUP = SceneRef("qq", "app", SceneKind.GROUP, "room")
GAME = CommandSpec("game.guess", "game", "guess", "猜数字")
BOARD = CommandSpec("cp.board", "cp", "board", "训练榜单")
RANK = CommandSpec("cp.rank", "cp", "rank", "题数排名")
PROFILE = CommandSpec("cp.cf", "cp", "cf", "竞赛账号")


def test_defaults_and_independent_exclusions():
    settings = Settings()
    for spec in (GAME, BOARD, RANK, PROFILE):
        assert scene_denial(settings, GROUP, spec) is None
    settings.obot_game_excluded_scenes = {GROUP.key: "请在休息时段娱乐。"}
    assert scene_denial(settings, GROUP, GAME) == "请在休息时段娱乐。"
    assert scene_denial(settings, GROUP, BOARD) is None
    settings.obot_board_excluded_scenes = frozenset({GROUP.key})
    assert scene_denial(settings, GROUP, PROFILE) is None
    assert board_push_blocked(settings, "scene:" + GROUP.key, None)
    for scene in (
        SceneRef("qq", "other", SceneKind.GROUP, "room"),
        SceneRef("qq", "app", SceneKind.GROUP, "other"),
        SceneRef("qq", "app", SceneKind.C2C, "room"),
    ):
        for spec in (GAME, BOARD, RANK):
            assert scene_denial(settings, scene, spec) is None
        assert not board_push_blocked(settings, "scene:" + scene.key, None)


@pytest.mark.parametrize("spec", [GAME, BOARD, RANK])
async def test_shared_execution_and_help_check_precedes_superuser_grants(monkeypatch, spec):
    settings = Settings(obot_game_excluded_scenes={GROUP.key: ""}, obot_board_excluded_scenes={GROUP.key})
    platform = SimpleNamespace(normalize=lambda *_: SimpleNamespace(scene=GROUP))
    grant = AsyncMock(return_value=True)
    monkeypatch.setattr(permissions, "get_platform", lambda bot: platform)
    monkeypatch.setattr(permissions, "get_services", lambda: SimpleNamespace(settings=settings))
    monkeypatch.setattr(permissions, "permission_for", lambda role: grant)
    allowed = permissions.command_check(object(), object())
    assert not await allowed(spec)
    grant.assert_not_called()
    assert await allowed(PROFILE)
