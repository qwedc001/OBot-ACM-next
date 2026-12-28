from unittest.mock import AsyncMock

import pytest

from framework.clients.codeforces import CodeforcesClient
from framework.clients.http import UpstreamError


def result(at, verdict="OK", *, index="A", passed=5, uid=None):
    return {
        "id": at if uid is None else uid,
        "problem": {"index": index},
        "creationTimeSeconds": at,
        "verdict": verdict,
        "passedTestCount": passed,
    }


async def score(rows, start=1000.5):
    client = CodeforcesClient(None, interval=0)
    client._api = AsyncMock(return_value=rows)
    return await client.get_problem_status("Example", 1200, "A", start)


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([], (False, 0)),
        ([result(999)], (False, 0)),
        ([result(1000)], (True, 0)),
        ([result(1059)], (True, 0)),
        ([result(1060)], (True, 1)),
        ([result(1060), result(1010, "WRONG_ANSWER", passed=0)], (True, 1)),
        ([result(1060), result(1010, "WRONG_ANSWER", passed=1)], (True, 21)),
        ([result(1060), result(1001, "COMPILATION_ERROR"), result(1000, "SKIPPED")], (True, 1)),
        ([result(1060, "TESTING"), result(1059)], (True, 0)),
        ([result(1060), result(1059, "TESTING")], None),
        ([result(1059, "WRONG_ANSWER", passed=None)], None),
        ([result(1059), result(1060)], None),
        ([result(1059), result(1059)], None),
        ([{"creationTimeSeconds": 1060}], None),
        (None, None),
    ],
)
async def test_legacy_scoring_and_incomplete_records(rows, expected):
    assert await score(rows) == expected


async def test_all_pages_through_start_second_with_real_query_parameters():
    http = AsyncMock()
    rows = [result(1200 - i, index="B") for i in range(100)]
    rows += [result(1060)]
    rows += [result(1000, "WRONG_ANSWER", uid=5000 + i) for i in range(100)]
    rows += [result(999 - i, "WRONG_ANSWER") for i in range(300)]
    offsets = []

    async def get_json(url, *, params, **kwargs):
        assert url.endswith("/contest.status")
        assert params["contestId"] == 1200 and params["handle"] == "Example"
        offset = params["from"]
        offsets.append(offset)
        return {"status": "OK", "result": rows[offset - 1 : offset - 1 + params["count"]]}

    http.get_json.side_effect = get_json
    client = CodeforcesClient(http, interval=0)
    assert await client.get_problem_status("Example", 1200, "A", 1000.5) == (True, 2001)
    assert offsets == [1, 101, 201]


@pytest.mark.parametrize("failure", [UpstreamError("page unavailable"), None, "repeat", "out_of_order"])
async def test_partial_or_inconsistent_second_page_is_not_a_score(failure):
    client = CodeforcesClient(None, interval=0)
    page = [result(1200 - i) for i in range(100)]
    if failure == "repeat":
        failure = [page[-1]]
    elif failure == "out_of_order":
        failure = [result(1300)]
    client._api = AsyncMock(side_effect=[page, failure])
    assert await client.get_problem_status("Example", 1200, "A", 1000) is None


async def test_incomplete_window_is_deferred_at_the_page_budget():
    async def page(method, **params):
        start = 5000 - params["from"]
        return [result(start - i) for i in range(params["count"])]

    client = CodeforcesClient(None, interval=0)
    client._api = AsyncMock(side_effect=page)
    assert await client.get_problem_status("Example", 1200, "A", 1000) is None
    assert client._api.await_count == 20
