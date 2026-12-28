from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.board import BoardError, BoardRenderError
from framework.clients.artifacts import ArtifactClient, ArtifactUnavailable
from framework.clients.jobs import JobQueue
from framework.clients.renderer import RenderClient
from framework.contracts import AccessDenied
from framework.services.boards import _user_uid
from framework.views.board_user import BoardUserBackend

from .test_board_visibility import group, snapshot
from .test_boards import bind, context, service, token


@pytest.mark.parametrize("suffix", ["\u034f", "\ufe00", "\u115f", "\u200b", "\U000e0100"])
def test_lookup_normalizes_both_sides_and_rejects_duplicate_uids(suffix):
    data = {
        "rankings": [{"user": {"name": f"Al{suffix}icé", "uid": "1"}}],
        "submissions": [{"user": {"name": "AlicX", "uid": 2}}],
    }
    assert _user_uid(data, f" A{suffix}lice\u0301 ") == "1"
    assert _user_uid(data, "AlicX") == "2"
    assert _user_uid(data, "Alic") is None
    data["submissions"][0]["user"]["name"] = "Alicé"
    with pytest.raises(BoardError, match="UID"):
        _user_uid(data, "Alicé")


@pytest.mark.parametrize("during", ["render", "failure", "read", "expiry"])
async def test_rebind_stops_card_instead_of_resolving_again(database, tmp_path, during):
    boards = service(database, tmp_path)
    await bind(boards)
    ctx = context()
    query = await boards.user_query(ctx, "id", "42")
    boards.hydro.user = AsyncMock()

    async def replace():
        await boards.submit(await token(boards), "https://new.example.com", "example", "synthetic")

    async def render(actor, model):
        assert model["host"] == query.config.host
        if during in {"render", "failure"}:
            await replace()
        if during == "failure":
            raise BoardRenderError("unavailable")
        return SimpleNamespace(id="artifact")

    async def read(*args):
        await replace()
        if during == "expiry":
            raise ArtifactUnavailable
        return b"stale"

    boards.peeper.render.side_effect = render
    boards.peeper.artifacts = SimpleNamespace(read=read)
    with pytest.raises(BoardError, match="配置已改变"):
        await boards.user_card(ctx, "id", "42", None, query)
    with pytest.raises(BoardError, match="配置已改变"):
        await boards.user(ctx, "id", "42", query=query)
    boards.hydro.user.assert_not_awaited()


async def test_private_card_and_text_share_one_exact_name_resolution(database, tmp_path):
    boards = service(database, tmp_path)
    await bind(boards)
    boards.hydro.daily.return_value = snapshot()
    boards.hydro.user = AsyncMock(return_value="profile")
    ctx = context()
    query = await boards.user_query(ctx, "name", "Sam\u034fple")
    boards.peeper.render.side_effect = BoardRenderError("unavailable")
    assert await boards.user_card(ctx, "name", "Sample", None, query) is None
    model = boards.peeper.render.await_args.args[1]
    assert (model["kind"], model["value"]) == ("id", "1")
    boards.hydro.daily.reset_mock()
    text = await boards.user(ctx, "name", "Sample", query=query)
    assert text.startswith("profile") and "50.00%" in text
    assert boards.hydro.user.await_args.args[-1] == "1"
    boards.hydro.daily.assert_not_awaited()


async def test_group_card_uses_only_the_public_model_in_an_isolated_renderer(database, tmp_path):
    boards = service(database, tmp_path)
    ctx = await group(boards)
    boards.hydro.daily.return_value = snapshot()
    boards.hydro.user = AsyncMock()
    jobs = JobQueue(workers=1)
    await jobs.start()
    artifacts = ArtifactClient(tmp_path / "artifacts", database)
    renderer = RenderClient(jobs, artifacts)
    renderer.register("board_user", BoardUserBackend())
    boards.renderer = renderer
    boards.peeper.artifacts = artifacts
    try:
        query = await boards.user_query(ctx, "name", "Sample")
        assert query.profile.card() == {
            "name": "Sample",
            "uid": "1",
            "metrics": (("提交次数", "2"), ("平均分", "50.00"), ("AC 率", "50.00%")),
        }
        card = await boards.user_card(ctx, "name", "Sample", None, query)
        assert card.parts[1].source.startswith(b"\x89PNG")
        assert jobs.completed == 1
        boards.peeper.render.assert_not_awaited()
        boards.hydro.user.assert_not_awaited()
    finally:
        await renderer.close()
        await jobs.close()


@pytest.mark.parametrize("error", [ArtifactUnavailable(), AccessDenied()])
async def test_missing_card_can_fall_back_but_access_denial_stops(database, tmp_path, error):
    boards = service(database, tmp_path)
    ctx = await group(boards)
    boards.hydro.daily.return_value = snapshot()
    boards.renderer = SimpleNamespace(render=AsyncMock(return_value=SimpleNamespace(id="image")))
    boards.peeper.artifacts = SimpleNamespace(read=AsyncMock(side_effect=error))
    query = await boards.user_query(ctx, "id", "1")
    if isinstance(error, AccessDenied):
        with pytest.raises(AccessDenied):
            await boards.user_card(ctx, "id", "1", None, query)
    else:
        assert await boards.user_card(ctx, "id", "1", None, query) is None
        result = await boards.user(ctx, "id", "1", query=query)
        assert "Sample" in result and "private" not in result
    boards.hydro.daily.assert_awaited_once()
    boards.peeper.render.assert_not_awaited()
