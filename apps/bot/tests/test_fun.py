"""Controlled draws, bounds, resource recovery and shared picker failures."""

import json
import re
from collections import Counter
from random import Random
from unittest.mock import AsyncMock

import pytest

from framework.clients.http import UpstreamError
from framework.services.fun import FunService


@pytest.fixture
def fun(tmp_path):
    return FunService(AsyncMock(), rng=Random(1337), answers=tmp_path / "dazs_ans.json")


async def test_choose_positions_and_empty_options(fun):
    observed = set()
    for _ in range(100):
        reply = await fun.choose("春 还是 夏,秋，冬")
        observed.add(int(re.search(r"第(\d+)个", reply)[1]))
    assert observed == {1, 2, 3, 4}
    for text in ("", "茶", "茶, ", "茶还是", "，茶", "茶,，咖啡", "茶还是 还是水"):
        assert "非空选项" in await fun.choose(text)
    assert "500" in await fun.choose("茶," + "水" * 499)


async def test_shuffle_preserves_all_symbols_with_repetition(fun):
    for original in ("a", "🫖茶 茶 🐈🐈", "abcde" * 100):
        reply = await fun.shuffle(original)
        assert Counter(reply.removeprefix("[Random Shuffle]\n\n")) == Counter(original)
    for invalid in (" ", "", "a" * 501):
        assert "500" in await fun.shuffle(invalid)


async def test_integer_is_inclusive_in_both_orders_and_allows_equal_bounds(fun):
    for low, high in ((-2, 2), (2, -2)):
        results = {int((await fun.integer(low, high)).split()[-1]) for _ in range(100)}
        assert results == set(range(-2, 3))
    for value in (-(10**9), 0, 10**9):
        assert int((await fun.integer(value, value)).split()[-1]) == value
    assert "参数过大" in await fun.integer(-(10**9) - 1, 1)
    assert "参数过大" in await fun.integer(0, 10**9 + 1)


async def test_sequence_is_a_permutation_and_bounded(fun):
    for size in (1, 7, 500):
        message = await fun.sequence(size)
        values = json.loads(message.removeprefix("[Rand Sequence]\n\n"))
        assert sorted(values) == list(range(1, size + 1))
    for invalid in (-1, 0, 501, 10**9):
        assert "[1, 500]" in await fun.sequence(invalid)


async def test_answers_not_required_at_start_and_recover_after_install(fun):
    assert await fun.answer() == "[答案之书] <empty>"
    assert await fun.answer(" ") == "[答案之书] <empty>"
    assert "500" in await fun.answer("x" * 501)
    assert "资源缺失" in await fun.answer("明天见吗")
    for data in (b"[]", b"{}", b'["", "yes"]', b"[1]", b"bad json", b"\xff", b" " * 262145):
        fun.answers.write_bytes(data)
        assert "资源无法读取" in await fun.answer("明天见吗")
    fun.answers.write_text('["是的。"]', encoding="utf-8")
    assert await fun.answer("明天见吗") == "[答案之书] 是的。"


async def test_atcoder_result_and_failures(fun):
    picker = fun.atcoder.pick_problem
    picker.return_value = dict(
        index="A", title="A. Train", contest_id="abc001", difficulty=0, url="https://example.com"
    )
    reply = await fun.atcoder_problem("abc", "0")
    picker.assert_awaited_once_with("abc", "0")
    assert "A. Train" in reply and "A. A." not in reply and "难度: *0" in reply
    picker.return_value = None
    assert "未找到" in await fun.atcoder_problem("all")
    picker.side_effect = ValueError("internal data")
    assert "格式有误" in await fun.atcoder_problem("abc")
    picker.side_effect = UpstreamError("internal data")
    reply = await fun.atcoder_problem("all")
    assert "失败" in reply and "internal data" not in reply
