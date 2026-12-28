"""Deliver a selected card once. Only a definitely unsent first image may fall back to text."""

from ..clients.reply import DeliveryFailed, UnsupportedContent
from ..messages import Image
from ..responses import text_chunks
from ..services.cards import CardReply


async def send_cards(reply, result: CardReply):
    if result.pages:
        try:
            await reply.send(result.pages[0])
        except DeliveryFailed as error:
            if not error.definitely_unsent:
                raise
        except UnsupportedContent:
            pass
        else:
            for page in result.pages[1:]:
                await reply.send(page)
            await reply.finish()
            return
    for chunk in text_chunks(result.text):
        await reply.send(chunk)
    await reply.finish()


def can_draw(bot, reply):
    return reply.supports(bot.adapter.get_name(), Image)


async def send_link(bot, context, services, reply, text, url):
    result = await services.cards.link(context.actor, text, url, images=can_draw(bot, reply))
    await send_cards(reply, result)
