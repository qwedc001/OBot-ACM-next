"""Keep empty search pages distinct from broken or incomplete rankings."""

from unittest.mock import AsyncMock

import pytest

from framework.clients.http import UpstreamError
from framework.clients.nowcoder import NowcoderClient


def page(rows, count=3):
    return {"msg": "OK", "data": {"rankData": rows, "basicInfo": {"pageCount": count}}}


async def test_second_page_hit_and_empty_last_page_keep_original_filter():
    http = AsyncMock()
    winner = {"ranking": 23, "userName": "Alice"}
    http.get_json.side_effect = [page([]), page([winner]), page([])]
    result = await NowcoderClient(http).standings(123, " Alice ")
    assert result["rank_data"] == [winner]
    base = {"id": "123", "limit": 0, "searchUserName": "Alice"}
    assert [call.kwargs["params"] for call in http.get_json.await_args_list] == [
        base,
        {**base, "page": 2},
        {**base, "page": 3},
    ]


@pytest.mark.parametrize(
    "broken",
    [page(None), page({}, 1), page([], -1), page([], True), page([], "3"), {"msg": "OK", "data": {}}],
)
async def test_malformed_rankings_are_not_reported_as_empty(broken):
    http = AsyncMock()
    http.get_json.return_value = broken
    with pytest.raises(UpstreamError):
        await NowcoderClient(http).standings(123)


async def test_empty_standings_and_repeated_or_failed_pages():
    http = AsyncMock()
    client = NowcoderClient(http)
    first = page([{"userName": "Alice"}])
    http.get_json.side_effect = [page([], 0), first, first, first, {"msg": "FAIL"}]
    assert (await client.standings(123))["rank_data"] == []
    with pytest.raises(UpstreamError, match="repeated"):
        await client.standings(123)
    with pytest.raises(UpstreamError, match="API error"):
        await client.standings(123)


async def test_large_standings_have_a_bounded_query_budget():
    http = AsyncMock()
    client = NowcoderClient(http)
    http.get_json.return_value = page([{"ranking": rank} for rank in range(1, 12)], 999999)
    assert len((await client.standings(123))["rank_data"]) == 11
    http.get_json.assert_awaited_once()
    http.get_json.reset_mock()
    http.get_json.return_value = page([], 999999)
    with pytest.raises(UpstreamError, match="limit"):
        await client.standings(123)
    assert http.get_json.await_count == 20
