"""Synthetic HTTP and service boundaries for public contest queries."""

import asyncio
from time import monotonic
from unittest.mock import AsyncMock

import pytest

from framework.cf_rating import MAX_PLAYERS, RatingField
from framework.clients.codeforces import CodeforcesClient
from framework.clients.http import UpstreamError
from framework.clients.nowcoder import NowcoderClient
from framework.services.boards import BoardError, verdict_code
from framework.services.standings import StandingsService

from .test_boards import bind, context
from .test_boards import service as board_service

CONTEST = {"id": 2057, "name": "Demo", "phase": "FINISHED"}
ROW = {
    "party": {"participantType": "CONTESTANT", "members": [{"handle": "Alice"}]},
    "rank": 2,
    "points": 500,
    "penalty": 35,
    "problemResults": [{"bestSubmissionTimeSeconds": 0}, {"rejectedAttemptCount": 2}],
}
CHANGES = [
    {"handle": handle, "rank": rank, "oldRating": old, "newRating": old + delta}
    for rank, (handle, old, delta) in enumerate(
        [("Bob", 1500, 55), ("Alice", 1600, 5), ("Carol", 1400, -34)], 1
    )
]


def success(data):
    return {"status": "OK", "result": data}


@pytest.fixture
async def service():
    cf = CodeforcesClient(AsyncMock(), interval=0)
    nk = NowcoderClient(AsyncMock())
    standings = StandingsService(cf, nk)
    try:
        yield standings
    finally:
        await asyncio.gather(standings.close(), cf.close(), nk.close())


async def test_one_rate_gate_and_shared_requests_for_concurrent_waiters(service):
    observed = []
    service.cf.interval = 0.012

    async def respond(url, *, params, **kwargs):
        observed.append((url.rsplit("/", 1)[1], params, monotonic()))
        return success(
            [
                [{"handle": "Alice"}],
                {"contest": CONTEST, "rows": [ROW]},
                CHANGES,
            ][len(observed) - 1]
        )

    service.cf.http.get_json.side_effect = respond
    replies = await asyncio.gather(*(service.codeforces("Alice", "2057") for _ in range(4)))
    assert len(set(replies)) == 1
    assert [method for method, _, _ in observed] == [
        "user.info",
        "contest.standings",
        "contest.ratingChanges",
    ]
    assert observed[1][1] == {"contestId": 2057, "handles": "Alice", "showUnofficial": "true", "lang": "en"}
    assert all(b[2] - a[2] >= 0.01 for a, b in zip(observed, observed[1:], strict=False))
    assert all(
        part in replies[0] for part in ("位次 2", "总分 500", "失败 2", "通过 1", "表现分估计", "实际变化 +5")
    )


async def test_live_prediction_never_claims_official_change(service):
    contest = {**CONTEST, "phase": "CODING", "name": "Educational Round"}
    rows = [
        {**ROW, "rank": change["rank"], "party": {**ROW["party"], "members": [{"handle": change["handle"]}]}}
        for change in CHANGES
    ]
    rated = [{"handle": c["handle"], "rating": c["oldRating"]} for c in CHANGES]
    service.cf.http.get_json.side_effect = [
        success([{"handle": "Alice"}]),
        success({"contest": contest, "rows": [ROW]}),
        success({"rows": rows}),
        success(rated),
    ]
    result = await service.codeforces("Alice", "2057")
    assert "预测变化" in result and "实际变化" not in result
    assert RatingField.live(contest, rows, rated).describe("Bob").startswith("表现分估计 ∞")
    assert RatingField.live(contest, [ROW] * (MAX_PLAYERS + 1), rated) is None
    rated[1]["rating"] = 2100
    assert "未计入" in RatingField.live(contest, rows, rated).describe("Alice")


async def test_cf_validation_and_non_participation_are_distinct(service):
    http = service.cf.http.get_json
    assert "比赛 ID" in await service.codeforces("Alice", "-1")
    assert "CF 账号" in await service.codeforces("alice;bob", "1")
    http.assert_not_awaited()
    missing = {"status": "FAILED", "comment": "not found"}
    found = success([{"handle": "Alice"}])
    http.side_effect = [
        missing,
        found,
        missing,
        found,
        success({"contest": CONTEST, "rows": []}),
        UpstreamError("sensitive"),
        found,
        success({"contest": CONTEST, "rows": "malformed"}),
    ]
    for expected in ("用户不存在", "比赛不存在", "未参赛", "暂时无法获取", "暂时无法获取"):
        result = await service.codeforces("Alice", "2057")
        assert expected in result and "sensitive" not in result
        service.queries.invalidate()


@pytest.mark.parametrize(
    "failure", [TimeoutError(), UpstreamError("sensitive"), success([]), success([{}, {}])]
)
async def test_cf_optional_rating_does_not_hide_standings(service, failure):
    service.cf.http.get_json.side_effect = [
        success([{"handle": "Alice"}]),
        success({"contest": CONTEST, "rows": [ROW]}),
        failure,
    ]
    text = await service.codeforces("Alice", "2057")
    assert "位次 2" in text and "暂不可用" in text and "sensitive" not in text


async def test_cf_practice_has_no_rank_or_prediction(service):
    practice = {**ROW, "party": {**ROW["party"], "participantType": "PRACTICE"}}
    service.cf.http.get_json.side_effect = [
        success([{"handle": "Alice"}]),
        success({"contest": CONTEST, "rows": [practice]}),
    ]
    result = await service.codeforces("Alice", "2057")
    assert "练习" in result and "位次" not in result and "Rating" not in result


async def test_nowcoder_legacy_name_lookup_and_numeric_disambiguation(service):
    service.nk.find_contest = AsyncMock(side_effect=["9", "42", None])
    service.nk.http.get_json.return_value = {"msg": "OK", "data": {"rankData": []}}
    assert "比赛 9" in await service.nowcoder("Alice", "Summer Camp")
    assert "比赛 42" in await service.nowcoder("123", "Summer Camp", by_name=True)
    assert "比赛 123" in await service.nowcoder("123", "Alice")
    assert "没有找到" in await service.nowcoder("Alice", "Missing")
    assert service.nk.find_contest.await_count == 3
    assert service.nk.http.get_json.await_args.kwargs["params"]["searchUserName"] == "Alice"


def test_long_and_short_verdict_names():
    for alias, expected in (
        ("accepted", "AC"),
        ("WrongAnswer", "WA"),
        ("time limit exceeded", "TLE"),
        ("Memory-Exceeded", "MLE"),
        ("rj", "WA"),
        ("hk", "HKD"),
        ("re", "RE"),
    ):
        assert verdict_code(alias) == expected
    with pytest.raises(BoardError):
        verdict_code("unknown")


async def test_internal_board_api_keeps_strict_verdict_codes(database, tmp_path):
    boards = board_service(database, tmp_path)
    await bind(boards)
    ctx = context()
    config = await boards.choose(ctx)
    with pytest.raises(BoardError, match="评测类型"):
        await boards.image_for_config(ctx.actor, config, "now", verdict="Time Limit Exceeded")
