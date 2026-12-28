"""Offline checks for both commands, with the production AtCoder client and cached fixtures."""

from unittest.mock import AsyncMock

import pytest

from framework.clients.atcoder import CONTEST_TYPES, AtcoderClient
from framework.clients.http import UpstreamError
from framework.services.atcoder_problem import AtcoderProblemService


async def test_atcoder_result_and_failures():
    service = AtcoderProblemService(AsyncMock())
    picker = service.client.pick_problem
    picker.return_value = dict(
        index="A", title="A. Train", contest_id="abc001", difficulty=0, url="https://example.com"
    )
    reply = await service.pick("abc", "0")
    picker.assert_awaited_once_with("abc", "0")
    assert "A. Train" in reply and "A. A." not in reply and "难度: *0" in reply
    picker.return_value = None
    assert "未找到" in await service.pick("all")
    picker.side_effect = ValueError("internal data")
    assert "格式有误" in await service.pick("abc")
    picker.side_effect = UpstreamError("internal data")
    reply = await service.pick("all")
    assert "失败" in reply and "internal data" not in reply


@pytest.mark.parametrize("kind", ["abc", "arc", "agc", "ahc", "common", "sp", "all"])
async def test_both_argument_orders_reach_the_real_picker(kind):
    assert kind in CONTEST_TYPES
    series = {"common": "ahc", "all": "abc", "sp": "sponsor"}.get(kind, kind)
    http = AsyncMock()
    http.get_json.side_effect = [
        [{"id": "task", "contest_id": series + "001", "title": "A. Train", "problem_index": "A"}],
        {"task": {"difficulty": 900}},
    ]
    service = AtcoderProblemService(AtcoderClient(http))
    for args in ((kind, "900"), ("900", kind.upper())):
        assert "A. Train" in await service.pick(*args, require_type=True)
    assert "未找到" in await service.pick(kind, "-800--500")
    assert "格式有误" in await service.pick("invalid", "900")
    assert "格式有误" in await service.pick("900", require_type=True)
    assert http.get_json.await_count == 2
