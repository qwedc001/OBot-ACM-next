"""Color selection stays consistent through measurement, drawing and metadata."""

from dataclasses import asdict
from unittest.mock import Mock, patch

import pytest
from lxml import html

from framework.views.contests import ContestBackend
from framework.views.gradients import Gradient
from framework.views.help import HelpBackend
from framework.views.pickone import PickOneBackend
from framework.views.profile import ProfileBackend
from framework.views.takumi import CardRenderer

from .test_contests import NOW, SAMPLE
from .test_help import layout_model


@pytest.fixture
def gradients():
    return (
        Gradient("#42 First gradient", ("#4568DC", "#B06AB3")),
        Gradient("#43 Second gradient", ("#FF512F", "#F09819", "#008080")),
    )


@pytest.mark.parametrize("detail", [False, True])
def test_contest_reply_draws_and_labels_the_same_random_gradient(detail, gradients, monkeypatch):
    picker = Mock(side_effect=gradients)
    monkeypatch.setattr("framework.views.takumi.pick_gradient", picker)
    model = dict(title="比赛", now=NOW, items=[asdict(SAMPLE)], detail=detail)
    results = []
    for choice in gradients:
        renderer = CardRenderer()
        with patch.object(renderer._engine, "prepare", wraps=renderer._engine.prepare) as prepare:
            results.append(next(ContestBackend().pages(renderer, model)))
        document = html.fromstring(prepare.call_args.args[0])
        assert ", ".join(choice.colors) in document.xpath("//style")[0].text_content()
        assert document.xpath("//footer")[0].text_content().strip().endswith("配色 " + choice.name)
    assert picker.call_count == 2
    assert results[0].data != results[1].data and "_gradient" not in model


def test_help_reuses_the_filtered_palette_for_labels_and_all_pages(gradients, monkeypatch):
    chosen = gradients[0]
    picker = Mock(return_value=chosen)
    monkeypatch.setattr("framework.views.takumi.pick_gradient", picker)
    monkeypatch.setattr("framework.views.help.MAX_HEIGHT", 2200)
    renderer = CardRenderer()
    with patch.object(renderer._engine, "prepare", wraps=renderer._engine.prepare) as prepare:
        pages = list(HelpBackend().pages(renderer, layout_model((24, 2, 1))))
    assert len(pages) > 1
    picker.assert_called_once_with(dark=True)
    for index, call in enumerate(prepare.call_args_list[-len(pages) :], 1):
        document = html.fromstring(call.args[0])
        assert chosen.colors[-1] in document.xpath("//style")[0].text_content()
        assert (
            f"配色 {chosen.name} · 第 {index}/{len(pages)} 页" in document.xpath("//footer")[0].text_content()
        )


@pytest.mark.parametrize("view", ["profile", "pickone", "pickone-preview"])
def test_profile_and_pickone_visual_colours_do_not_follow_random_base_palette(view, monkeypatch):
    monkeypatch.setattr("framework.views.takumi.pick_gradient", Mock(side_effect=AssertionError))
    categories = [dict(label="猫", command_key="cats", keys=["cat"], image_count=3)]
    if view == "profile":
        backend = ProfileBackend()
        model = dict(
            platform="Codeforces", handle="Example", rating=1234, rank="Pupil", metrics=[], details=[]
        )
    elif view == "pickone":
        backend = PickOneBackend()
        model = dict(title="图鉴", items=categories)
    else:
        backend = PickOneBackend()
        model = dict(
            title="猫 · 预览",
            preview=True,
            categories=categories,
            category_key="cats",
            items=[dict(hash_id="0123456789abcdef", likes=1, comments=[], pickup_times=2)],
        )
    assert backend.render(model).data == backend.render(model).data
