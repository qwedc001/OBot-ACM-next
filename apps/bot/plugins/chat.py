"""Explicit text commands, addressed small talk and ordinary group events."""

from dataclasses import replace
from typing import Literal

from arclet.alconna import Args, Subcommand
from nonebot import get_driver, on_fullmatch, on_message
from nonebot.adapters import Bot, Event
from nonebot.plugin import PluginMetadata
from nonebot.typing import T_State

from framework.catalog import CommandDirectory, CommandSpec, catalog
from framework.contracts import interaction_key
from framework.integration.command_context import COMMAND_MATCHES, BotServices, CommandContext, Reply
from framework.integration.commands import supported_message, template_command
from framework.integration.platforms import get_platform, make_context

__plugin_meta__ = PluginMetadata(
    name="聊天互动",
    description="短时模式、效果与晚安，点名后回复关键词，普通群消息可用时识别复读",
    usage="/gamemode creative；/effect；/kill；/sleep",
    type="application",
)
catalog.register_directory(CommandDirectory(("fun", "mc"), "文字互动，仅能接收点名时不识别复读"))


def command(name, summary, usage, examples, *patterns):
    return template_command(
        CommandSpec(
            id=f"fun.mc.{name}",
            plugin_id="fun",
            directory=("fun", "mc"),
            name=name,
            aliases=(name,),
            example_alias=name,
            summary=summary,
            usage=usage,
            examples=examples,
        ),
        *patterns,
        block=True,
        priority=10,
    )


mode = command(
    "gamemode",
    "切换自己的临时模式",
    "/gamemode survival|creative|adventure|spectator",
    ("/gamemode creative", "/gamemode 0"),
    Subcommand("survival", alias=("s", "0", "default", "d", "5")),
    Subcommand("creative", alias=("c", "1")),
    Subcommand("adventure", alias=("a", "2")),
    Subcommand("spectator", alias=("6",)),
)
effect = command(
    "effect",
    "随机获得效果、查看剩余时长或清除效果",
    "/effect [status|now|clear]",
    ("/effect", "/effect status", "/effect clear"),
    Subcommand("status", alias=("now",)),
    Subcommand("clear"),
)
reset = command("kill", "随机返回营地并清除自身效果", "/kill", ("/kill",))
sleep = command(
    "sleep",
    "说晚安，偶尔会在 30–120 秒后回复早上好",
    "/sleep [joking|mc]",
    ("/sleep", "/sleep joking"),
    Args["style?", Literal["joking", "mc"]],
)


@mode.assign("$main")
async def mode_help(reply: Reply):
    await reply.finish("请选择模式，使用 /gamemode survival|creative|adventure|spectator。")


@mode.assign("survival")
async def survival(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(services.mc.mode(context, "生存"))


@mode.assign("creative")
async def creative(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(services.mc.mode(context, "创造"))


@mode.assign("adventure")
async def adventure(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(services.mc.mode(context, "冒险"))


@mode.assign("spectator")
async def spectator(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(services.mc.mode(context, "旁观者"))


@reset.assign("$main")
async def reset_player(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(services.mc.reset(context))


@effect.assign("$main")
async def add_effect(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(services.mc.effect(context))


@effect.assign("status")
async def status(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(services.mc.effect_status(context))


@effect.assign("clear")
async def clear(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(services.mc.clear(context))


async def send_sleep(bot, context, services, reply, style=None):
    try:
        route = get_platform(bot).send_target(bot, context.scene)
        target = replace(route, reply_id=context.event_id, reply_sequence=2)
    except (NotImplementedError, ValueError):
        target = None
    key = interaction_key(context)
    result = services.mc.sleep(context, target, style)
    try:
        await reply.send(result.text)
    except BaseException:
        services.mc.cancel(key, result.job_id)
        raise
    services.mc.schedule_wake(key, result.job_id, target)
    await reply.finish()


@sleep.assign("$main")
async def sleep_command(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, style: str | None = None
):
    await send_sleep(bot, context, services, reply, style)


async def ordinary(bot: Bot, event: Event, state: T_State):
    if state.get(COMMAND_MATCHES) or not await supported_message(bot, event):
        return False
    text = event.get_plaintext().lstrip()
    starts = get_driver().config.command_start
    if any(prefix and text.startswith(prefix) for prefix in starts):
        return False
    if not text and get_platform(bot).has_attachment(event):
        return False
    return event.is_tome() or get_platform(bot).public_group_message(event)


async def addressed(bot: Bot, event: Event, state: T_State):
    return event.is_tome() and await ordinary(bot, event, state)


goodnight = on_fullmatch(("晚安", "睡觉", "睡觉去了"), rule=addressed, priority=980, block=True)
chat = on_message(rule=ordinary, priority=990, block=False)


@goodnight.handle()
async def say_goodnight(bot: Bot, event: Event, services: BotServices, reply: Reply):
    context = await make_context(services, bot, event)
    if services.chat.allow_addressed(interaction_key(context), context.event_id):
        await send_sleep(bot, context, services, reply)


@chat.handle()
async def chat_text(bot: Bot, event: Event, services: BotServices, reply: Reply):
    text = event.get_plaintext().strip()
    if event.is_tome():
        context = await make_context(services, bot, event)
        if services.chat.allow_addressed(interaction_key(context), context.event_id):
            await reply.finish(await services.chat.keyword(text))
        return
    incoming = get_platform(bot).normalize(bot, event)
    if result := services.chat.repeat(incoming.scene, incoming.identity.key, text, incoming.event_id):
        await reply.finish(result, at_sender=False)
