import time
from collections import OrderedDict

from nonebot import get_driver
from nonebot.adapters import Bot, Event
from nonebot.exception import IgnoredException
from nonebot.message import event_preprocessor

from web.app import install_web

from ..contracts import SceneKind, SceneRef
from ..runtime import Services
from .api import build_internal_router
from .command_context import observe_delivery
from .platforms import get_platform, load_platforms, registered_platforms, supports_bot


def install_lifecycle(services: Services) -> None:
    driver = get_driver()
    load_platforms(services.settings.obot_platforms)

    async def startup():
        for platform in registered_platforms():
            services.clients.reply.register(
                platform.name, platform.build_message, platform.send_to, supported=platform.supported_segments
            )
        services.clients.reply.on_delivery = observe_delivery
        await services.start()

    driver.on_startup(startup)
    driver.on_shutdown(services.close)
    driver.server_app.include_router(build_internal_router(services))
    install_web(driver.server_app, services)
    # Bounded, process-local duplicate suppression, not a durable event ledger.
    seen: OrderedDict[tuple[str, str, SceneRef, bool, str], float] = OrderedDict()

    @event_preprocessor
    async def receive(bot: Bot, event: Event) -> None:
        if event.get_type() != "message" or not supports_bot(bot):
            return
        platform = get_platform(bot)
        if platform.sent_by_bot(bot, event):
            raise IgnoredException("Bot-authored message")
        now = time.monotonic()
        while seen and next(iter(seen.values())) < now - 120:
            seen.popitem(last=False)
        incoming = platform.normalize(bot, event)
        key = (
            bot.adapter.get_name(),
            bot.self_id,
            incoming.scene,
            # An addressed message can arrive under two native event names.
            # An earlier unaddressed copy must not swallow the actual command.
            event.is_tome(),
            incoming.event_id,
        )
        if key in seen:
            raise IgnoredException("Duplicate message event")
        seen[key] = now
        if len(seen) > 4096:
            seen.popitem(last=False)
        services.telemetry.last_received_at = time.time()
        if incoming.scene.kind == SceneKind.GROUP:
            actor = await services.identities.resolve(incoming.identity)
            await services.scene_access.observe(actor, incoming.scene, await platform.group_admin(bot, event))

    @driver.on_bot_connect
    async def connected(bot: Bot) -> None:
        services.telemetry.connected_bots.add(f"{bot.adapter.get_name()}:{bot.self_id}")

    @driver.on_bot_disconnect
    async def disconnected(bot: Bot) -> None:
        services.telemetry.connected_bots.discard(f"{bot.adapter.get_name()}:{bot.self_id}")
