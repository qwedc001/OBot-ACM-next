"""Offline QR decoding, resource failures, recipe disambiguation and actual worker output."""

import asyncio
import io
import json
from unittest.mock import AsyncMock, Mock

import pytest
import zxingcpp
from PIL import Image as Pillow

from framework.clients.artifacts import ArtifactClient
from framework.clients.jobs import JobQueue, QueueFull
from framework.clients.renderer import RenderClient
from framework.messages import Message
from framework.recipes import find_recipe
from framework.responses import text_chunks
from framework.services.cards import CardService
from framework.views.tools import ColorBackend, QrBackend, RecipeBackend

from .conftest import ROOT, USER


def codes(data):
    with Pillow.open(io.BytesIO(data)) as source:
        return [symbol.bytes for symbol in zxingcpp.read_barcodes(source)]


def save(file, value):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(value, encoding="utf-8")


@pytest.fixture
def cards(tmp_path):
    renderer = Mock(render_pages=AsyncMock(side_effect=QueueFull()))
    return CardService(renderer, tmp_path / "dishes", tmp_path / "colors")


async def test_color_sources_and_value_formats(cards):
    assert "不可用" in (await cards.color(USER)).text
    assert "请选择" in (await cards.color(USER, "../jp")).text
    color = cards.colors / "chinese_traditional.json"
    for broken in ("{", "[]", "{}", " " * 262145, '[{"name":"x","id":"x","color":"red;"}]'):
        save(color, broken)
        assert "不可用" in (await cards.color(USER)).text
    item = json.dumps([dict(name="靛", id="dian", color="#0000ff")])
    save(color, item)
    save(cards.colors / "nippon_traditional.json", item)
    for option in ("", "ZH", "chinese_traditional", "中国色", "日本", "nippon-traditional", "JP"):
        caption = (await cards.color(USER, option, images=False)).text
        assert ("日本传统色" if option in ("日本", "nippon-traditional", "JP") else "中国传统色") in caption
        assert "靛 dian" in caption and "#0000FF" in caption
        assert "0, 0, 255" in caption and "240°, 100%, 100%" in caption
    cards.renderer.render_pages.assert_not_awaited()
    assert "#0000FF" in (await cards.color(USER)).text


async def test_qr_limits_and_no_echo_on_failure(cards):
    assert "请输入" in (await cards.qr(USER, "  \n")).text
    assert "1024" in (await cards.qr(USER, "甲" * 342)).text
    assert "无法发送" in (await cards.qr(USER, "private", images=False)).text
    cards.renderer.render_pages.assert_not_awaited()
    value = "甲" * 341 + "<"
    reply = (await cards.qr(USER, value)).text
    assert "无法发送" in reply and value not in reply
    cards.renderer.render_pages.assert_awaited_once_with(USER, "qr", {"text": value})


@pytest.mark.parametrize(
    "text", ["中日  空格 & < > {{ text }}", "https://example.org/?q=1+x&v=%26", "a" * 1024]
)
def test_qr_decodes_after_full_layout(text):
    image = QrBackend().render({"text": text})
    assert codes(image.data) == [text.encode()]


def test_color_code_and_swatch():
    image = ColorBackend().render(
        {
            "name": "松柏绿",
            "source": "中国传统色",
            "id": "songbailv",
            "hex": "#276B65",
            "rgb": "39, 107, 101",
            "hsv": "175°, 64%, 42%",
        }
    )
    assert codes(image.data) == [b"https://gradients.app/zh/color/276b65"]
    with Pillow.open(io.BytesIO(image.data)) as picture:
        assert picture.getpixel((600, 320))[:3] == (39, 107, 101)


async def test_cook_exact_multiple_and_untrusted_paths(cards, tmp_path):
    dishes = cards.dishes
    assert "为空" in (await cards.cook(USER)).text
    save(
        dishes / "热菜/豆腐.md",
        "# 豆腐\n## 用料\n- 豆腐\n<!-- note -->\n![图](https://example.org)\n[详情](../private)",
    )
    save(dishes / "小吃/豆腐.md", "# 豆腐\n- 测试小吃")
    save(dishes / "热菜/干豆腐.md", "# 干豆腐\n备用干豆腐")
    save(tmp_path / "secret.md", "private")
    (dishes / "hidden.md").symlink_to(tmp_path / "secret.md")
    assert "找不到" in (await cards.cook(USER, "../secret")).text
    assert "找不到" in (await cards.cook(USER, "hidden")).text
    assert "找到 2" in (await cards.cook(USER, "豆腐")).text
    assert "找到 3" in (await cards.cook(USER, "豆")).text
    assert "超出" in (await cards.cook(USER, "豆腐 0")).text
    assert "超出" in (await cards.cook(USER, "豆腐 3")).text
    assert "小吃" in (await cards.cook(USER, "豆腐 1")).text
    reply = (await cards.cook(USER, "豆腐 2", images=False)).text
    assert "用料" in reply and "详情" in reply
    assert "note" not in reply and "https" not in reply and "private" not in reply
    assert "备用" in (await cards.cook(USER, "干豆腐")).text
    save(dishes / "太长.md", "x" * 32769)
    assert "超出" in (await cards.cook(USER, "太长")).text


async def test_recipe_name_that_ends_in_a_number_precedes_choice(cards):
    save(cards.dishes / "汤.md", "# 汤\n- 清水")
    save(cards.dishes / "汤 2.md", "# 汤 2\n- 番茄")
    assert "番茄" in (await cards.cook(USER, "汤 2")).text
    assert "清水" in (await cards.cook(USER, "汤 1")).text
    save(cards.dishes / "汤类" / "汤 2.md", "# 汤 2\n- 洋葱")
    assert "找到 2" in (await cards.cook(USER, "汤 2")).text
    assert "洋葱" in (await cards.cook(USER, "汤 2 2")).text


async def test_long_recipe_output_and_text_fallback(cards):
    lines = [f"- 第{i}步，取出备好的食材，混合均匀后放在一旁备用。" for i in range(160)]
    save(cards.dishes / "示例.md", "# 示例\n## 操作\n" + "\n".join(lines))
    recipe = find_recipe(cards.dishes, "")
    images = list(RecipeBackend().render_pages({"name": recipe.name, "lines": recipe.lines}))
    assert 1 < len(images) <= 6
    assert all(image.width == 1088 and image.height <= 8192 for image in images)
    fallback = text_chunks((await cards.cook(USER)).text)
    assert all(len(part) <= 1500 for part in fallback)
    assert "".join(fallback) == "\n".join(("菜谱 · 示例", "## 操作", *lines))


async def test_concurrent_actor_qr_artifacts_use_the_isolated_worker(tmp_path, database):
    jobs = JobQueue(workers=2, capacity=4, timeout=30)
    renderer = RenderClient(jobs, ArtifactClient(tmp_path, database))
    cards = CardService(renderer, tmp_path)
    await jobs.start()
    try:
        outputs = await asyncio.gather(cards.qr(USER, "甲一"), cards.qr(ROOT, "乙二"))
        for result, text in zip(outputs, ("甲一", "乙二"), strict=True):
            (message,) = result.pages
            assert text not in result.text
            assert isinstance(message, Message)
            assert message.parts[0].content == "二维码"
            assert not message.parts[1].allow_transform
            assert codes(message.parts[1].source) == [text.encode()]
    finally:
        await renderer.close()
        await jobs.close()


@pytest.mark.parametrize("color", ["#FDEFF2", "#808080", "#818181"])
def test_rounded_color_code_survives_both_ink_colors(color):
    image = ColorBackend().render(
        {
            "name": "示例色",
            "source": "日本传统色",
            "id": "example",
            "hex": color,
            "rgb": ", ".join(map(str, bytes.fromhex(color[1:]))),
            "hsv": "—",
        }
    )
    assert image.width == 1664
    assert codes(image.data) == [f"https://gradients.app/zh/color/{color[1:].lower()}".encode()]
    with Pillow.open(io.BytesIO(image.data)) as picture:
        assert picture.convert("RGB").getpixel((600, 320)) == tuple(bytes.fromhex(color[1:]))


def test_qr_keeps_four_empty_modules_around_the_symbol():
    from framework.views.tools import qr_symbol

    text = "中" * 341 + "x"
    image = QrBackend().render({"text": text})
    symbol = qr_symbol(text, 916)
    width = image.width
    cell = width // (symbol["side"] // 2)
    gap = 4 * cell
    edges = [
        (0, 0, width, gap),
        (0, 0, gap, width),
        (width - gap, 0, width, width),
        (0, width - gap, width, width),
    ]
    with Pillow.open(io.BytesIO(image.data)) as picture:
        assert all(picture.crop(edge).convert("L").getextrema() == (255, 255) for edge in edges)
    assert codes(image.data) == [text.encode()]
