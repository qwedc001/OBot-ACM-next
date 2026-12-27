from dataclasses import replace
from unittest.mock import patch

import pytest
from lxml import html

from framework.views.contests import ContestBackend, item_markup
from framework.views.help import HelpBackend
from framework.views.pickone import PickOneBackend
from framework.views.takumi import CardRenderer

from .test_contests import SAMPLE
from .test_help import layout_model


@pytest.mark.parametrize("elapsed,percent", [(0, 0), (1800, 50), (3600, 100), (7200, 100)])
def test_et_counts_elapsed_time_up_and_fills_the_original_index_bar(elapsed, percent):
    contest = replace(SAMPLE, start=10000, duration=3600, judging="正在重测")
    markup = html.fromstring(item_markup(contest, 10000 + elapsed, 2))
    assert markup.xpath("//div[@class='et']/text()") == [f"{percent}% ET"]
    track = markup.xpath("//div[@class='track']")[0]
    if percent:
        assert float(track[0].get("style").split(":")[1].strip("%")) == percent
    else:
        assert not len(track)


def test_original_tips_survive_information_area_replacement():
    renderer = CardRenderer()
    categories = [dict(label="猫", command_key="cats", keys=["猫"], image_count=3)]
    for backend, model, expected in (
        (HelpBackend(), layout_model((1,)), "实线参数必填，虚线参数选填"),
        (
            ContestBackend(),
            {"title": "今日比赛", "items": [], "now": 10000},
            "数据源于平台数据爬取/API调用/手动填写，仅供参考",
        ),
        (
            PickOneBackend(),
            {"title": "图鉴", "items": categories},
            "发送 /来只 加类别关键词或别名即可随机获取表情包，支持模糊匹配与多候选挑选.",
        ),
    ):
        with patch.object(renderer._engine, "prepare", wraps=renderer._engine.prepare) as prepare:
            next(backend.pages(renderer, model))
        document = html.fromstring(prepare.call_args.args[0])
        assert document.xpath("//footer/div[@class='tip']/*/text()") == ["Tips:", expected]
        assert document.xpath("//footer/div[@class='credits']")
