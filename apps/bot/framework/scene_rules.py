"""Operator exclusions apply before role checks, including help and scheduled boards."""

from .catalog import CommandSpec
from .config import Settings
from .contracts import SceneKind, SceneRef


def scene_denial(settings: Settings, scene: SceneRef, spec: CommandSpec) -> str | None:
    if spec.plugin_id == "game" and scene.key in settings.obot_game_excluded_scenes:
        return settings.obot_game_excluded_scenes[scene.key].strip()[:200] or "本会话已禁用游戏。"
    if (
        spec.id in {"cp.board", "cp.rank", "board.manage"}
        and scene.key in settings.obot_board_excluded_scenes
    ):
        return "本会话已禁用榜单。"
    return None


def board_push_blocked(settings: Settings, scope: str, target: dict | None) -> bool:
    excluded = settings.obot_board_excluded_scenes
    if not excluded:
        return False
    if scope.startswith("scene:"):
        return scope.removeprefix("scene:") in excluded
    # Private bindings belong to an actor. Only the stored destination
    # identifies which of their conversations should receive the push.
    if not target or not target.get("bot_id"):
        return False
    kind = SceneKind.C2C if target["kind"] == SceneKind.C2C else SceneKind.DIRECT
    return SceneRef(target["adapter"].lower(), target["bot_id"], kind, target["id"]).key in excluded
