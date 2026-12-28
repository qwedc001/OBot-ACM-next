"""All OBot pages use the measured footer and the same escaped catalog fields."""

from unittest.mock import patch

import pytest
from lxml import html

from framework import __version__
from framework.views.footer import COPYRIGHT, PROJECT_URL, CardFooter
from framework.views.help import HelpBackend, command_block, usage_parts
from framework.views.profile import ProfileBackend
from framework.views.takumi import CardRenderer

from .test_help import layout_model


@pytest.mark.parametrize("dark,width", [(False, 1216), (True, 916), (False, 400)])
def test_information_area_measures_wrapping_and_draws_every_line_inside_canvas(dark, width):
    renderer = CardRenderer()
    with patch.object(renderer._engine, "prepare", wraps=renderer._engine.prepare) as prepare:
        image = renderer.card("测试", width=width + 256, dark=dark, detail="配色 #187 Decent")
    document = html.fromstring(prepare.call_args.args[0])
    assert document.xpath("//footer/div[@class='credits']/p/text()") == [
        f"OBot's Next ACM Bot · v{__version__}",
        PROJECT_URL,
        COPYRIGHT + " · 配色 #187 Decent",
    ]
    assert image.width == width + 256 and image.height > 550
    if width == 400:
        wide = renderer.card("测试", width=1216 + 256, dark=dark, detail="配色 #187 Decent")
        assert image.height > wide.height


def test_help_every_page_has_readable_information_and_page_number(monkeypatch):
    monkeypatch.setattr("framework.views.help.MAX_HEIGHT", 2200)
    model = layout_model((24, 2, 1))
    renderer = CardRenderer()
    gradient = renderer.gradient(dark=True)
    with patch.object(CardFooter, "lines", wraps=CardFooter.lines) as footer:
        pages = list(HelpBackend().pages(renderer, model))
    assert len(pages) > 1
    for index, call in enumerate(footer.call_args_list[-len(pages) :], 1):
        assert call.args == (f"配色 {gradient.name}",)
        assert call.kwargs == {"page": index, "total": len(pages)}


def test_profile_keeps_information_below_all_content():
    renderer = CardRenderer()
    with patch.object(renderer._engine, "prepare", wraps=renderer._engine.prepare) as prepare:
        next(
            ProfileBackend().pages(
                renderer,
                dict(
                    platform="Codeforces",
                    handle="Example",
                    rating=1234,
                    rank="Pupil",
                    metrics=[],
                    details=[],
                    sections=[dict(title="最近提交", lines=["P100A · AC"])],
                ),
            )
        )
    document = html.fromstring(prepare.call_args.args[0])
    assert document.xpath("//article/*[last()]/self::footer")
    assert "P100A · AC" in document.xpath("//article/div")[0].text_content()
    assert document.xpath("//footer/div[@class='credits']/p/text()")[-1] == COPYRIGHT + " · 配色 #008000"


def test_help_parameter_notation_aliases_permissions_and_injection():
    assert usage_parts("/board history <日期> [配置名]") == [
        ("/board history", ""),
        ("日期", "param required"),
        ("配置名", "param optional"),
    ]
    command = layout_model((1,))["groups"][0]["commands"][0]
    command.update(
        usage="/board history <日期> [配置名]",
        aliases=["历史"],
        permission="group_admin",
        summary="</div><img src=x> {{ unsafe }}",
        examples=["/历史 2026-01-01"],
    )
    block = html.fromstring(command_block(command))
    assert block.xpath("//span[@class='permission']/text()") == ["群管"]
    assert not block.xpath("//img")
    assert "别名：/历史" in block.text_content() and "示例：/历史 2026-01-01" in block.text_content()
    assert "{{ unsafe }}" in block.text_content()


def test_help_keeps_the_active_prefix_on_usage_aliases_and_fallback():
    command = layout_model((1,))["groups"][0]["commands"][0]
    command.update(prefix="!", name="cf", aliases=["用户"], usage="!cf；!cf bind <账号>")
    block = html.fromstring(command_block(command))
    assert [row[0].text for row in block.xpath("//div[@class='usage']")] == ["!cf", "!cf bind"]
    assert "别名：!用户" in block.text_content()
    command.update(prefix="+", usage="")
    block = html.fromstring(command_block(command))
    assert block.xpath("//div[@class='usage']/span/text()") == ["+cf"]
    command["mode"] = "keyword"
    block = html.fromstring(command_block(command))
    assert block.xpath("//div[@class='usage']/span/text()") == ["cf"]
    assert "别名：用户" in block.text_content()


def test_help_long_enum_wraps_between_choices_without_losing_separators():
    command = layout_model((1,))["groups"][0]["commands"][0]
    command["usage"] = "/fun.mc.gamemode survival|creative|adventure|spectator"
    block = html.fromstring(command_block(command))
    spans = block.xpath("//div[@class='usage']/span")
    assert "".join(part.text for part in spans) == command["usage"]
    assert [part.text for part in spans[1:]] == ["creative|", "adventure|", "spectator"]
    command["usage"] = "/test <a|b> [x|y]"
    block = html.fromstring(command_block(command))
    assert block.xpath("//span[@class='param required']/text()") == ["a|", "b"]
    assert block.xpath("//span[@class='param optional']/text()") == ["x|", "y"]


def test_command_usage_keeps_newlines_and_nested_parameter_ownership():
    command = layout_model((1,))["groups"][0]["commands"][0]
    command["usage"] = (
        "/cf contest\n/cf bind <账号>；/cf rank [人数 [配置名]] 或 /cf duel <invite|accept> [对手]"
    )
    block = html.fromstring(command_block(command))
    rows = block.xpath("//div[@class='usage']")
    assert [row[0].text for row in rows] == ["/cf contest", "/cf bind", "/cf rank", "/cf duel"]
    assert rows[1].xpath("./span[@class='param required']/text()") == ["账号"]
    assert rows[2].xpath("./span[@class='param optional']/text()") == ["人数", "配置名"]
    assert rows[3].xpath("./span[@class='param required']/text()") == ["invite|", "accept"]
    assert rows[3].xpath("./span[@class='param optional']/text()") == ["对手"]
    assert "[" not in block.text_content() and "]" not in block.text_content()


def test_single_command_has_its_own_canvas_and_rows_grow_with_usage():
    model = layout_model((1,))
    command = model["groups"][0]["commands"][0]
    renderer = CardRenderer()
    command["usage"] = "/cf contest"
    short = next(HelpBackend().pages(renderer, model))
    command["usage"] = "\n".join(f"/cf option{i} <账号>" for i in range(14))
    tall = next(HelpBackend().pages(renderer, model))
    assert short.width == tall.width == 1172
    assert tall.height > short.height + 13 * 60
