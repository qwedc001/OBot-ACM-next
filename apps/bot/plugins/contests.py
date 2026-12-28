"""Public contest queries, reviewed imports and scene-scoped daily delivery."""

from typing import Literal

from arclet.alconna import Args, MultiVar, Subcommand
from nonebot.adapters import Bot, Event
from nonebot.plugin import PluginMetadata

from framework.catalog import CommandSpec
from framework.contests import SOURCES
from framework.contracts import Role
from framework.integration.command_context import BotServices, CommandContext, Reply
from framework.integration.commands import template_command
from framework.integration.permissions import configured_grant
from framework.integration.platforms import get_platform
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
        usage="/今日比赛 [all|cf|atc|nk|manual] 或 /今日比赛 <关键词> [序号]",
        examples=("/今日比赛", '/今日比赛 "Example Round" 2'),
    ),
    Args["query", str, "all"]["position", str, None],
    priority=9,
    block=True,
)
push = template_command(
    CommandSpec(
        id="cp.contest_push",
        plugin_id="cp",
        name="contest_push",
        summary="管理本会话的今日比赛推送，每天北京时间 09:00",
        aliases=("比赛推送", "contest-push"),
        example_alias="比赛推送",
        permission=Role.SUPERUSER,
        usage="/比赛推送 [on|off|status]",
        examples=("/比赛推送 on", "/比赛推送 status", "/比赛推送 off"),
    ),
    Args["operation", Literal["on", "off", "status"], "status"],
    priority=9,
    block=True,
)
manual = template_command(
    CommandSpec(
        id="cp.contest_import",
        plugin_id="cp",
        name="contest_import",
        summary="提交手动比赛，需在工作台审核并下发",
        aliases=("导入比赛", "contest-import"),
        example_alias="导入比赛",
        permission=Role.SUPERUSER,
        usage="/导入比赛 <平台> <简称> <名称> <北京时间YYMMDDhhmmss> <时长秒> [补充信息]",
        examples=('/导入比赛 ICPC 示例赛 "Example Round" 270310130000 18000 示例大学',),
    ),
    Args["platform", str]["abbr", str]["name", str]["start", str]["duration", str]["supplement", str, ""],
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


async def send_match(bot, context, services, reply, keyword, position, *, window):
    if position is not None and position not in {"1", "2", "3", "4", "5"}:
        await reply.finish("请输入 1–5 的候选序号，多词比赛名请用双引号括起。")
    messages = await services.contests.detail(
        context,
        keyword,
        window=window,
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
        await send_match(bot, context, services, reply, keyword, position, window="recent")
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
    bot: Bot,
    context: CommandContext,
    services: BotServices,
    reply: Reply,
    query: str = "all",
    position: str | None = None,
):
    if position is None and (query == "all" or query in SOURCES):
        await send_list(bot, context, services, reply, today=True, source=query)
        return
    await send_match(bot, context, services, reply, query, position, window="today")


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
        await send_match(bot, context, services, reply, query, " ".join(rest) or None, window="recent")
        return
    messages = await services.contests.detail(
        context, " ".join((query, *rest)), image_available=reply.supports(bot.adapter.get_name(), Image)
    )
    for message in messages:
        await reply.send(message)
    await reply.finish()


@push.assign("operation", "status")
async def handle_push_status(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(
        await services.contest_admin.status(context) + "\n/比赛推送 on 开启，/比赛推送 off 关闭。"
    )


@push.assign("operation", "on")
async def handle_push_on(
    bot: Bot, event: Event, context: CommandContext, services: BotServices, reply: Reply
):
    try:
        target = get_platform(bot).send_target(bot, context.scene)
    except NotImplementedError:
        await reply.finish("当前平台不支持主动推送。")
    await reply.finish(await services.contest_admin.enable(context, target, configured_grant(bot, event)))


@push.assign("operation", "off")
async def handle_push_off(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(await services.contest_admin.disable(context))


@manual.assign("$main")
async def handle_import(
    context: CommandContext,
    services: BotServices,
    reply: Reply,
    platform: str,
    abbr: str,
    name: str,
    start: str,
    duration: str,
    supplement: str = "",
):
    await reply.finish(
        await services.contest_admin.submit(context, platform, abbr, name, start, duration, supplement)
    )
