from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from framework.board import BoardError
from framework.contracts import AccessDenied, Role
from framework.models import BoardSnapshot

from .conftest import ROOT
from .test_boards import bind, context, service


async def group(boards):
    admin = context(role=Role.GROUP_ADMIN, group="room")
    await bind(boards, admin)
    await boards.confirm(admin, "xxxoj")
    return admin


def snapshot():
    user = {"uid": 1, "name": "Sample", "register_at": 0, "email": "private@example.com", "bio": "private"}
    return {
        "rankings": [{"user": user}, {"user": {"uid": "2", "name": "Idle", "register_at": 0}}],
        "submissions": [
            {"user": user, "score": 100, "verdict": "Accepted"},
            {"user": user, "score": 0, "verdict": "Wrong Answer"},
        ],
    }


@pytest.mark.parametrize("role", [Role.EVERYONE, Role.GROUP_ADMIN, Role.SUPERUSER])
@pytest.mark.parametrize("kind,value", [("id", "1"), ("name", "Sample")])
async def test_shared_profile_only_contains_snapshot_fields(database, tmp_path, role, kind, value):
    boards = service(database, tmp_path)
    await group(boards)
    boards.hydro.daily.return_value = snapshot()
    boards.hydro.user = AsyncMock(return_value="private")
    ctx = context(ROOT, role=role, group="room")
    result = await boards.user(ctx, kind, value)
    assert result == "用户 Sample (UID 1)\n\n今日提交：2 次\n平均分：50.00\nAC率：50.00%"
    with pytest.raises(BoardError):
        await boards.user_image(ctx, kind, value)
    for other in (context(ROOT, role, "other"), context(ROOT, role)):
        with pytest.raises(BoardError, match="没有匹配"):
            await boards.user(other, kind, value)
    boards.hydro.daily.assert_awaited_once()
    boards.hydro.user.assert_not_awaited()
    boards.peeper.render.assert_not_awaited()


async def test_shared_lookup_distinguishes_idle_missing_and_ambiguous(database, tmp_path):
    boards = service(database, tmp_path)
    ctx = await group(boards)
    data = snapshot()
    data["rankings"].append({"user": {"uid": 3, "name": "Sam\u034fple", "register_at": 0}})
    boards.hydro.daily.return_value = data
    assert "暂无提交" in await boards.user(ctx, "id", "2")
    for kind, query in (("name", "Sam"), ("id", "4")):
        assert "未找到" in await boards.user(ctx, kind, query)
    with pytest.raises(BoardError, match="UID"):
        await boards.user(ctx, "name", "Sample")
    assert "UID 3" in await boards.user(ctx, "id", "3")


async def test_revoked_scope_stops_after_snapshot_collection(database, tmp_path):
    boards = service(database, tmp_path)
    ctx = await group(boards)
    check = AsyncMock(side_effect=[True, False])
    with pytest.raises(AccessDenied):
        await boards.user(replace(ctx, command_allowed=check), "id", "1")
    boards.hydro.daily.assert_awaited_once()


async def test_replacing_binding_disables_push_and_invalidates_cached_and_pending_reads(database, tmp_path):
    boards = service(database, tmp_path)
    ctx = await group(boards)
    await boards.push(ctx, True, None, {"adapter": "QQ", "kind": "group", "id": "room", "bot_id": "bot"})
    old = await boards.choose(ctx)
    await boards.daily_update()

    async def replace_binding(*args, **kwargs):
        await group(boards)
        return snapshot()

    boards.hydro.daily.side_effect = replace_binding
    with pytest.raises(BoardError, match="配置已改变"):
        await boards.user(ctx, "id", "1")
    current = await boards.choose(ctx)
    assert current.revision != old.revision
    assert current.push_target is None
    async with database() as session:
        assert await session.scalar(select(BoardSnapshot)) is None
    boards.hydro.daily.reset_mock()
    with pytest.raises(BoardError, match="配置已改变"):
        await boards.snapshot(old, "2020-01-01")
    await boards.daily_push()
    boards.hydro.daily.assert_not_awaited()
    boards.peeper.render.assert_not_awaited()


async def test_image_bytes_recheck_binding_after_artifact_read(database, tmp_path):
    boards = service(database, tmp_path)
    ctx = await group(boards)
    boards.peeper.render.return_value = SimpleNamespace(id="artifact")

    async def read(*args):
        await group(boards)
        return b"old"

    boards.peeper.artifacts = SimpleNamespace(read=read)
    with pytest.raises(BoardError, match="配置已改变"):
        await boards.image_bytes(ctx, "now")


async def test_active_push_rechecks_authority_and_target_after_artifact_read(database, tmp_path):
    boards = service(database, tmp_path)
    ctx = await group(boards)
    await boards.push(ctx, True, None, {"adapter": "QQ", "kind": "group", "id": "room", "bot_id": "bot"})
    boards.reply = SimpleNamespace(send_to=AsyncMock())
    boards.peeper.render.return_value = SimpleNamespace(id="artifact")
    boards.peeper.artifacts = SimpleNamespace(read=AsyncMock(return_value=b"image"))
    with pytest.raises(AccessDenied):
        await boards.test_push(replace(ctx, command_allowed=AsyncMock(side_effect=[True, False])))

    async def disable(*args):
        await boards.push(ctx, False, None, None)
        return b"image"

    boards.peeper.artifacts.read.side_effect = disable
    await boards.daily_push()
    boards.reply.send_to.assert_not_awaited()


async def test_hidden_users_do_not_reappear_through_submissions(database, tmp_path):
    boards = service(database, tmp_path)
    admin = await group(boards)
    boards.hydro.daily.return_value = snapshot()
    await boards.configure(admin, {"show_unrated": False, "exclude_uid": [1]}, "xxxoj")
    for kind, value in (("id", "1"), ("name", "Sample")):
        assert "未找到" in await boards.user(admin, kind, value)
    assert "Idle" in await boards.user(admin, "id", "2")


async def test_missing_old_and_future_snapshots_do_not_start_network_queries(database, tmp_path):
    boards = service(database, tmp_path)
    config = await boards.choose(await group(boards))
    for day in ("2020-01-01", "9999-12-31"):
        with pytest.raises(BoardError):
            await boards.snapshot(config, day)
    boards.hydro.daily.assert_not_awaited()


@pytest.mark.parametrize("operation", ["starred", "configure", "unbind", "push"])
async def test_group_management_rechecked_after_config_lookup(database, tmp_path, operation):
    boards = service(database, tmp_path)
    admin = await group(boards)
    before = await boards.choose(admin, "xxxoj")
    ctx = replace(admin, command_allowed=AsyncMock(side_effect=[True, False]))
    args = {
        "starred": (False, "xxxoj"),
        "configure": ({"show_unrated": False}, "xxxoj"),
        "unbind": ("xxxoj",),
        "push": (True, "xxxoj", {"kind": "group"}),
    }
    with pytest.raises(AccessDenied):
        await getattr(boards, operation)(ctx, *args[operation])
    after = await boards.choose(admin, "xxxoj")
    assert after.options == before.options and after.push_target == before.push_target
