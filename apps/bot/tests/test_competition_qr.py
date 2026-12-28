"""A decoded public link and one delivery attempt per already-selected problem."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest

from framework.clients.reply import DeliveryFailed, UnsupportedContent
from framework.integration.card_replies import send_link
from framework.services.cards import CardService
from framework.views.tools import QrBackend

from .conftest import USER
from .test_tool_cards import codes


@pytest.fixture
def delivery(tmp_path):
    renderer = Mock()
    renderer.render_pages = AsyncMock(return_value=(SimpleNamespace(id="qr"),))
    renderer.artifacts.read = AsyncMock(return_value=b"image")
    services = SimpleNamespace(cards=CardService(renderer, tmp_path))
    reply = Mock(send=AsyncMock(), finish=AsyncMock())
    reply.supports.return_value = True
    return Mock(), SimpleNamespace(actor=USER), services, reply


@pytest.mark.parametrize("path", ["cf-problem", "atc-problem", "submit"])
async def test_only_the_selected_public_url_is_rendered(delivery, path):
    _, _, services, reply = delivery
    renderer = services.cards.renderer
    url = "https://example.org/" + path
    text = "示例账号 Demo · 验证码 synthetic\n" + url
    renderer.artifacts.read.return_value = QrBackend().render({"text": url}).data
    await send_link(*delivery, text, url)
    renderer.render_pages.assert_awaited_once_with(USER, "qr", {"text": url})
    renderer.artifacts.read.assert_awaited_once_with(USER, "qr")
    reply.send.assert_awaited_once()
    caption, image = reply.send.await_args.args[0].parts
    assert caption.content == text and not image.allow_transform
    assert codes(image.source) == [url.encode()]
    reply.finish.assert_awaited_once_with()


@pytest.mark.parametrize("error", [UnsupportedContent(), DeliveryFailed(definitely_unsent=True)])
async def test_unsent_image_reuses_the_exact_text(delivery, error):
    _, _, services, reply = delivery
    reply.send.side_effect = (error, None)
    await send_link(*delivery, "选中题目", "https://example.org/problem")
    services.cards.renderer.render_pages.assert_awaited_once()
    assert reply.send.await_count == 2
    assert reply.send.await_args == call("选中题目")
    reply.finish.assert_awaited_once_with()


async def test_uncertain_delivery_does_not_replay_the_link(delivery):
    _, _, _, reply = delivery
    reply.send.side_effect = DeliveryFailed()
    with pytest.raises(DeliveryFailed):
        await send_link(*delivery, "选中题目", "https://example.org/problem")
    reply.send.assert_awaited_once()
    reply.finish.assert_not_awaited()


@pytest.mark.parametrize(
    ("supported", "url"),
    [(False, "https://example.org/submit"), (True, None), (True, "https://example.org/" + "x" * 1024)],
)
async def test_no_render_without_a_sendable_link(delivery, supported, url):
    _, _, services, reply = delivery
    reply.supports.return_value = supported
    await send_link(*delivery, "本次结果", url)
    services.cards.renderer.render_pages.assert_not_awaited()
    reply.send.assert_awaited_once_with("本次结果")
    reply.finish.assert_awaited_once_with()
