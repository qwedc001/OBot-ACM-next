"""Offline game transitions, scene boundaries and isolated card delivery."""

import asyncio
import io
from dataclasses import replace
from random import Random
from unittest.mock import Mock

import pytest
from PIL import Image

from framework.clients.artifacts import ArtifactClient
from framework.clients.jobs import JobQueue, QueueFull
from framework.clients.renderer import RenderClient
from framework.contracts import RequestContext, SceneKind, SceneRef
from framework.games import IDLE_SECONDS, Sessions
from framework.games.garden import SHAPES, Garden, harvest, rotate, stamp
from framework.games.guess import Code, Interval
from framework.services.games import GamesService

from .conftest import ROOT, USER

A = RequestContext(USER, SceneRef("qq", "app", SceneKind.GROUP, "group-A"), "test")
B = replace(A, scene=replace(A.scene, external_id="group-B"))


@pytest.fixture
def games():
    return GamesService(Mock(spec=RenderClient), rng=Random(42))


def test_sessions_isolate_private_users_apps_groups_and_expire_after_valid_move():
    clock = [0]
    store = Sessions[str](clock=lambda: clock[0], capacity=2)
    other = replace(A, actor=ROOT)
    private = replace(A, scene=replace(A.scene, kind=SceneKind.DIRECT))
    store.save(A, "group")
    assert store.get(other) == "group"
    assert store.get(replace(A, scene=replace(A.scene, app_id="second"))) is None
    assert store.get(B) is store.get(private) is None
    store.save(private, "private")
    assert store.get(replace(private, actor=ROOT)) is None
    store.save(B, "other")
    assert store.get(A) is None
    clock[0] = IDLE_SECONDS
    assert store.get(B) is store.get(private) is None


def test_channels_with_matching_local_ids_do_not_expose_another_guilds_code(games):
    first = replace(A, scene=SceneRef("qq", "app", SceneKind.CHANNEL, "channel", "guild-a"))
    second = replace(first, actor=ROOT, scene=replace(first.scene, guild_id="guild-b"))
    games.start_code(first)
    assert "没有进行" in games.stop_code(second).caption
    assert games.codes.get(first) and not games.codes.get(second)
    lock = games.delivery(first, "1a2b")
    assert lock is not games.delivery(second, "1a2b")
    assert lock is games.delivery(replace(first, actor=ROOT), "1a2b")


def test_interval_repeated_start_limits_and_exact_win(games):
    for _ in range(100):
        game = Interval.start(games.rng)
        assert 1 <= game.low <= game.target <= game.high <= 50000 and game.high - game.low >= 100
    games.intervals.save(A, Interval(1, 101, 50))
    assert "已经开始" in games.start_interval(A).caption
    assert "不计数" in games.guess_interval(A, 102).caption
    assert "[50, 101]" in games.guess_interval(A, 49).caption
    assert "[50, 50]" in games.guess_interval(A, 51).caption
    assert games.intervals.get(A).trials == 2
    assert "100.00%" in games.guess_interval(A, 50).caption
    assert not games.intervals.get(A)
    assert "没有进行" in games.stop_interval(A).caption


def test_distinct_digits_history_only_discloses_target_after_finish(games):
    for _ in range(100):
        target = Code.start(games.rng).target
        assert 4 <= len(target) == len(set(target)) <= 6 and target[0] != "0"
    games.codes.save(A, Code("1234"))
    for invalid in ("-123", "１２３４", "1134", "0123", "123", "12345", "1_34"):
        assert not games.guess_code(A, invalid).model
    assert games.codes.get(A).trials == 0
    for _ in range(20):
        result = games.guess_code(A, "1325")
        assert "1A2B" in result.caption and "1234" not in str(result)
    snapshot = result.model
    assert len(snapshot["history"]) == 12
    assert "已经开始" in games.start_code(A).caption
    won = games.guess_code(A, "1234")
    assert won.model["answer"] == "1234" and won.model["trials"] == 21
    assert not snapshot["answer"] and snapshot["trials"] == 20
    assert games.codes.get(A) is None


def test_independent_games_expire_without_refresh_on_invalid_input():
    clock = [0]
    games = GamesService(Mock(spec=RenderClient), clock=lambda: clock[0])
    games.start_interval(A)
    games.start_code(A)
    games.start_garden(A)
    games.start_code(B)
    clock[0] = IDLE_SECONDS - 1
    games.guess_interval(A, 0)
    games.guess_code(A, "1111")
    games.plant(A, 0, 0)
    games.plant(B, 0, 1)
    assert "答案是" in games.stop_code(B).caption and games.codes.get(A)
    clock[0] += 1
    for turn in (games.stop_interval(A), games.stop_code(A), games.show_garden(A)):
        assert "过期" in turn.caption
    assert "开始" in games.start_code(A).caption


def test_garden_rotation_edges_overlay_and_harvest():
    for piece, (_, shape) in enumerate(SHAPES):
        assert rotate(shape, 4) == shape
        for turns in range(4):
            field = Garden.start(16, Random(1)).field
            width = len(rotate(shape, turns)[0])
            planted = stamp(field, piece, turns, 17 - width)
            assert planted and sum(bool(x) for row in planted for x in row) == sum(
                s.count("#") for s in shape
            )
            assert stamp(field, piece, turns, 18 - width) is None
            assert stamp(field, piece, turns, 0) is None
    assert rotate(("##", "#."), 1) == ("##", ".#")
    assert harvest(((1, 1, 2), (1, 3, 4))) == (((0, 0, 0), (0, 0, 0)), 2)
    assert stamp(((1, 1), (0, 0)), 0, 0, 1) == ((1, 1), (1, 1))


def test_garden_scoring_rejected_move_undo_and_forced_end(games):
    assert "宽度" in games.start_garden(A, 15).caption
    original = replace(Garden.start(16, games.rng), piece=0)
    games.gardens.save(A, original)
    assert "已经开始" in games.start_garden(A).caption
    games.plant(A, 0, 1)
    first = replace(games.gardens.get(A), piece=0)
    games.gardens.save(A, first)
    assert "收获 1 片" in games.plant(A, 0, 1).caption
    after = games.gardens.get(A)
    assert after.score == 12 and after.moves == 2 and after.field == original.field
    for turns, column in ((0, 17), (100, 2), (-1, 2), (1, 0)):
        games.plant(A, turns, column)
        assert games.gardens.get(A) is after
    assert "扣除" in games.undo(A).caption
    assert games.gardens.get(A) == replace(first, score=first.score - 5, previous=None)
    assert "不能连续" in games.undo(A).caption
    assert "游戏结束" in games.stop_garden(A).caption
    assert not games.gardens.get(A)
    games.gardens.save(A, Garden(((0, 0),), 0))
    assert "已无处" in games.plant(A, 0, 1).caption
    assert not games.gardens.get(A)


async def test_pending_picture_is_local_and_cancellation_releases_delivery(games):
    started = asyncio.Event()

    async def delayed(*args):
        started.set()
        await asyncio.Future()

    games.renderer.render.side_effect = delayed
    turn = games.start_code(A)

    async def draw():
        async with games.delivery(A, "1a2b"):
            await games.present(A, turn, images=True)

    task = asyncio.create_task(draw())
    await started.wait()
    assert games.delivery(A, "1a2b").locked()
    games.start_code(B)
    async with games.delivery(B, "1a2b"):
        assert games.codes.get(B)
    games.start_garden(A)
    async with games.delivery(A, "tt"):
        assert games.gardens.get(A)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not games.delivery(A, "1a2b").locked()
    games.renderer.render.side_effect = QueueFull()
    field = games.show_garden(A)
    fallback = await games.present(A, field, images=True)
    assert "待种植" in fallback and "1234567890" in fallback
    assert await games.present(A, field, images=False) == fallback


async def test_cards_use_worker_artifacts(database, tmp_path):
    pytest.importorskip("takumi_py")
    jobs = JobQueue(workers=1, timeout=20)
    await jobs.start()
    renderer = RenderClient(jobs, ArtifactClient(tmp_path, database))
    games = GamesService(renderer, rng=Random(42))
    try:
        games.codes.save(A, Code("123456", 12, (("123465", 4, 2),) * 12))
        for turn in (games.start_code(A), games.start_garden(A), games.plant(A, 1, 1)):
            message = await games.present(A, turn, images=True)
            with Image.open(io.BytesIO(message.parts[1].source)) as png:
                assert png.format == "PNG" and png.width == 1172 and 700 <= png.height < 3000
    finally:
        await renderer.close()
        await jobs.close()


def test_native_games_matchers():
    import subprocess
    import sys
    from pathlib import Path

    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "tests.games_probe"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0 and "games ok" in result.stdout, result.stdout + result.stderr
