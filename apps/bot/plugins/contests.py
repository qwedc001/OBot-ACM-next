"""Public contest queries: native templates, one handler for each operation."""

from typing import Literal

from arclet.alconna import Args, MultiVar, Subcommand
from nonebot.adapters import Bot, Event
from nonebot.plugin import PluginMetadata

from framework.catalog import CommandSpec
from framework.integration.command_context import BotServices, CommandContext, Reply
from framework.integration.commands import template_command
from framework.messages import Image

__plugin_meta__ = PluginMetadata(
    name="比赛查询",
    description="今日、近日比赛聚合与详情",
    usage="/contest [recent|today] [all|cf|atc|nk|manual]；/contest detail <关键词>",
    type="application",
    supported_adapters=None,
)

Source = Literal["all", "cf", "atc", "nk", "manual"]
contests = template_command(
    CommandSpec(
        id="cp.contest",
        plugin_id="cp",
        name="contest",
        summary="查询今日、近日比赛或单场详情，默认返回图片",
        aliases=("contest", "contests", "比赛", "近日比赛", "最近的比赛"),
        example_alias="contest",
        usage="/contest [recent|today|detail] [参数] 或 /contest <关键词> [序号]",
        examples=("/contest", "/contest today", "/contest recent cf", "/contest detail ABC", "/比赛 Cup 2"),
    ),
    Args["keyword?", str]["position?", str],
    Subcommand("recent", Args["source", Source, "all"]),
    Subcommand("today", Args["source", Source, "all"]),
    Subcommand("detail", Args["query", str]["rest", MultiVar(str, "*")]),
    quoted_action="detail",
    priority=10,
    block=True,
)
today = template_command(
    CommandSpec(
        id="cp.today_contests",
        plugin_id="cp",
        name="today_contests",
        summary="查询今日进行的比赛，包含跨日比赛",
        aliases=("今日比赛", "今天比赛", "今天的比赛", "今日的比赛"),
        example_alias="今日比赛",
        usage="/today_contests [all|cf|atc|nk|manual]",
        examples=("/today_contests",),
    ),
    Args["source", Source, "all"],
    priority=9,
    block=True,
)


async def send_list(bot, context, services, reply, *, today=False, source="all"):
    messages = await services.contests.listing(
        context,
        today=today,
        source=source,
        image_available=reply.supports(bot.adapter.get_name(), Image),
    )
    for message in messages:
        await reply.send(message)
    await reply.finish()


async def send_recent_match(bot, context, services, reply, keyword, position):
    if position is not None and position not in {"1", "2", "3", "4", "5"}:
        await reply.finish("请输入 1–5 的候选序号，多词比赛名请用双引号括起。")
    messages = await services.contests.detail(
        context,
        keyword,
        recent=True,
        position=int(position) if position else None,
        image_available=reply.supports(bot.adapter.get_name(), Image),
    )
    for message in messages:
        await reply.send(message)
    await reply.finish()


@contests.assign("$main")
async def handle_contests(
    bot: Bot,
    context: CommandContext,
    services: BotServices,
    reply: Reply,
    keyword: str | None = None,
    position: str | None = None,
):
    if keyword is not None:
        await send_recent_match(bot, context, services, reply, keyword, position)
        return
    await send_list(bot, context, services, reply)


@contests.assign("recent")
async def handle_recent(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, source: str = "all"
):
    await send_list(bot, context, services, reply, source=source)


@contests.assign("today")
async def handle_today(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, source: str = "all"
):
    await send_list(bot, context, services, reply, today=True, source=source)


@today.assign("$main")
async def handle_today_alias(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, source: str = "all"
):
    await send_list(bot, context, services, reply, today=True, source=source)


@contests.assign("detail")
async def handle_detail(
    bot: Bot,
    event: Event,
    context: CommandContext,
    services: BotServices,
    reply: Reply,
    query: str,
    rest: tuple[str, ...] = (),
):
    original = event.get_plaintext().split(maxsplit=1)
    if len(original) == 2 and original[1].startswith(('"', "'")):
        await send_recent_match(bot, context, services, reply, query, " ".join(rest) or None)
        return
    messages = await services.contests.detail(
        context, " ".join((query, *rest)), image_available=reply.supports(bot.adapter.get_name(), Image)
    )
    for message in messages:
        await reply.send(message)
    await reply.finish()
