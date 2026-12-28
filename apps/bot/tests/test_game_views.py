"""Verify visible states with synthetic turns, without starting a bot."""

from io import BytesIO
from unittest.mock import patch

import pytest
from lxml import html
from PIL import Image

from framework.games.garden import Garden
from framework.games.guess import Code
from framework.views.games import CodeBackend, GardenBackend
from framework.views.takumi import CardRenderer


def render(backend, model):
    renderer = CardRenderer()
    with patch.object(renderer._engine, "prepare", wraps=renderer._engine.prepare) as prepare:
        (png,) = backend.pages(renderer, model)
    document = html.fromstring(prepare.call_args.args[0])
    assert len(document.xpath("//footer/div[@class='credits']/p")) == 3
    image = Image.open(BytesIO(png.data)).convert("RGB")
    assert image.size == (1172, png.height) and image.getpixel((0, 0))[:3] == (0, 0, 0)
    return document, image


@pytest.mark.parametrize(
    "history,ended,status",
    [
        ((), False, "进行中"),
        ((), True, "已结束"),
        ((("1234", 2, 1), ("5678", 0, 1)), False, "进行中"),
        ((("1234", 2, 1), ("1436", 4, 0)), True, "猜中了"),
    ],
)
def test_code_history_and_answer_are_separate(history, ended, status):
    model = Code("1436", len(history), history).board("", ended=ended).model
    document, image = render(CodeBackend(), model)
    assert status in document.xpath("//header")[0].text_content()
    assert bool(document.xpath("//div[contains(@class, 'answer')]")) is ended
    assert len(document.xpath("//div[@class='result']")) == len(history)
    assert max(image.getpixel((128, 128))[:3]) < 48


def test_code_history_is_numbered_from_the_first_visible_attempt():
    model = Code("123456", 14, (("654321", 0, 6),) * 12).board("").model
    document, _ = render(CodeBackend(), model)
    assert document.xpath("//b[@class='index']/text()") == [f"{n:02d}" for n in range(3, 15)]
    assert "仅显示最近 12 次" in document.text_content()


@pytest.mark.parametrize("columns,ended", [(16, False), (24, True)])
def test_garden_keeps_the_live_board_and_shows_rotations_only_while_playing(columns, ended):
    model = Garden(((0,) * columns,) * 12, piece=1).board("", ended=ended).model
    document, image = render(GardenBackend(), model)
    assert image.getpixel((128, 128))[:3] == (52, 52, 52)
    assert len(document.xpath("//svg")) == (1 if ended else 5)
    cells = document.xpath("(//svg)[1]/rect")
    assert len(cells) == 12 * columns
    assert [cell.get("fill") for cell in cells[:2]] == ["#000000", "#282828"]


def test_garden_undo_shows_restored_score_and_switches_hint():
    initial = Garden(((0,) * 20,) * 12, piece=1, score=11, moves=6)
    after = Garden(initial.field, piece=2, score=12, moves=7, previous=initial)
    _, undo = after.undo()
    before, _ = render(GardenBackend(), after.board("").model)
    assert "/tt undo" in before.text_content()
    restored, _ = render(GardenBackend(), undo.model)
    assert "当前得分：6，列数：20，已种植：6 步" in restored.text_content()
    assert "待种植 · 风铃" in restored.text_content()
    assert "/tt now" in restored.text_content() and "/tt undo" not in restored.text_content()
