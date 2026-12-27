"""Public profile templates: native parsing, one handler for each platform."""

import re

from arclet.alconna import Args, Subcommand
from nonebot.adapters import Bot
from nonebot.plugin import PluginMetadata

from framework.catalog import CommandSpec, catalog
from framework.clients.atcoder import CONTEST_TYPES
from framework.clients.reply import DeliveryFailed, UnsupportedContent
from framework.integration.command_context import BotServices, CommandContext, Reply
from framework.integration.commands import template_command
from framework.messages import Image, Message, Text
from framework.responses import text_chunks

__plugin_meta__ = PluginMetadata(
    name="竞赛账号",
    description="Codeforces、AtCoder 与牛客公开资料卡、题目检索、抽题、绑定及榜单查询",
    usage="/cf user <账号标识>；/cf prob [tag] [rating] [new]；/cf recent <handle> [count]；/cf tags；/cf bind [handle]；/cf unbind；/cf standing <handle> <比赛ID>；/atc user <账号标识>；/atc prob [比赛类型] [diff]；/nk user <账号标识>；/nk standing <ID> [handle]",
    type="application",
    supported_adapters=None,
)


def is_rating_range(val: str) -> bool:
    """Check if string is a numeric rating or rating range like 1500 or 1400-1600."""
    val = val.strip()
    if val.isdigit():
        return True
    if "-" in val:
        parts = val.split("-", 1)
        return parts[0].isdigit() and parts[1].isdigit()
    return False


def profile_command(
    name,
    label,
    aliases,
    example,
    *subcommands,
    extra_usage: tuple[str, ...] = (),
    extra_examples: tuple[str, ...] = (),
):
    usage_lines = [f"/{name} user <账号标识>", f"/{name} contest", *extra_usage]
    example_lines = [f"/{name} user {example}", f"/{name} contest", *extra_examples]
    spec = CommandSpec(
        id=f"cp.{name}",
        plugin_id="cp",
        name=name,
        aliases=aliases,
        example_alias=aliases[0],
        summary=f"{label} 公开账号、比赛和竞赛工具",
        usage="\n".join(usage_lines),
        examples=tuple(example_lines),
    )
    matcher = template_command(
        spec,
        Subcommand("user", Args["handle", str], alias=("identity", "id", "card", "info")),
        Subcommand("contest", alias=("contests",)),
        *subcommands,
        priority=10,
        block=True,
    )

    @matcher.assign("$main")
    async def handle_profile_help(reply: Reply):
        await reply.finish(catalog.command_help(spec))

    @matcher.assign("contest")
    async def handle_platform_contests(
        bot: Bot, context: CommandContext, services: BotServices, reply: Reply
    ):
        messages = await services.contests.listing(
            context, today=False, source=name, image_available=reply.supports(bot.adapter.get_name(), Image)
        )
        for message in messages:
            await reply.send(message)
        await reply.finish()

    return matcher


cf = profile_command(
    "cf",
    "Codeforces",
    ("cf", "codeforces"),
    "tourist",
    Subcommand("bind", Args["handle?", str]),
    Subcommand("unbind"),
    Subcommand(
        "prob",
        Args["arg1?", str]["arg2?", str]["arg3?", str],
        alias=("pick", "problem"),
    ),
    Subcommand("recent", Args["handle", str]["count", str, "5"]),
    Subcommand("logo", alias=("icon",)),
    Subcommand("standing", Args["handle", str]["contest_id", str], alias=("standings", "stand", "status")),
    Subcommand("tags", alias=("tag",)),
    Subcommand(
        "duel",
        Subcommand("challenge", Args["arg1?", str]["arg2?", str]["arg3?", str], alias=("start",)),
        Subcommand("accept", Args["pair_code", str]),
        Subcommand("finish"),
        Subcommand("giveup", alias=("cancel",)),
    ),
    extra_usage=(
        "/cf bind [handle]",
        "/cf unbind",
        "/cf prob [tag] [rating] [new]",
        "/cf recent <handle> [数量 1–99]",
        "/cf standing <handle> <比赛ID>",
        "/cf logo",
        "/cf tags",
        "/cf duel challenge [rating] [tag] [new]",
        "/cf duel start [tag] [rating] [new]",
        "/cf duel accept <pair_code>",
        "/cf duel finish",
        "/cf duel giveup",
    ),
    extra_examples=(
        "/cf bind tourist",
        "/cf prob dp 1800",
        "/cf recent tourist 5",
        "/cf standing tourist 2057",
        "/cf duel start dp 1600-1800 new",
        "/cf tags",
        "/cf duel challenge 1600-1800 math",
        "/cf duel accept 1234",
    ),
)
atc = profile_command(
    "atc",
    "AtCoder",
    ("atc", "atcoder"),
    "tourist",
    Subcommand("prob", Args["contest_type?", str]["diff?", str], alias=("problem", "pick")),
    extra_usage=("/atc prob [common|abc|arc|agc|ahc|sp|all] [难度/范围]",),
    extra_examples=("/atc prob abc 800-1200",),
)
nk = profile_command(
    "nk",
    "牛客",
    ("nk", "nc", "nowcoder"),
    "123456",
    Subcommand("standing", Args["contest_id", str]["handle?", str], alias=("standings", "stand", "status")),
    Subcommand("standing-name", Args["handle", str]["contest_name", str]),
    extra_usage=(
        "/nk standing <比赛ID> [用户标识]",
        "/nk standing <用户> <比赛名>",
        "/nk standing-name <用户> <比赛名>",
    ),
    extra_examples=(
        "/nk standing 98765",
        '/nk standing tourist "牛客暑期多校"',
        '/nk standing-name 1234 "牛客暑期多校"',
    ),
)


async def send_profile(bot, context, services, reply, platform, handle):
    await reply.finish(
        await services.profiles.reply(
            context, platform, handle, image_available=reply.supports(bot.adapter.get_name(), Image)
        )
    )


@cf.assign("user")
async def handle_codeforces_user(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, handle: str
):
    await send_profile(bot, context, services, reply, "codeforces", handle)


@cf.assign("bind")
async def handle_codeforces_bind(
    context: CommandContext, services: BotServices, reply: Reply, handle: str | None = None
):
    if handle:
        success, msg, _ = await services.cf_binding.start_binding(context, handle)
    else:
        success, msg = await services.cf_binding.confirm_binding(context)
        if success:
            ptt, history = await services.cf_duel.get_user_ptt(context.actor.id)
            msg += f"\n潜力值：{ptt} · 对战数：{len(history)}"
    await reply.finish(msg)


@cf.assign("unbind")
async def handle_codeforces_unbind(context: CommandContext, services: BotServices, reply: Reply):
    success, msg = await services.cf_binding.unbind(context)
    await reply.finish(msg)


@cf.assign("prob")
async def handle_codeforces_prob(
    context: CommandContext,
    services: BotServices,
    reply: Reply,
    arg1: str | None = None,
    arg2: str | None = None,
    arg3: str | None = None,
):
    try:
        tag, rating, newer = problem_filters(arg1, arg2, arg3)
    except ValueError as error:
        await reply.finish(str(error))
    _, msg, _ = await services.cf_problem.pick_problem(tag=tag, rating_range=rating, newer_only=newer)
    await reply.finish(msg)


def problem_filters(*values):
    """The two legacy parameter orders describe the same three filters."""
    tag, rating, newer = None, None, False
    for value in values:
        if value is None:
            continue
        if value.lower() == "new":
            if newer:
                raise ValueError("重复的参数：new")
            newer = True
        elif is_rating_range(value):
            if rating is not None:
                raise ValueError("请只指定一个难度或难度区间。")
            rating = value
        else:
            if tag is not None or len(value) > 64:
                raise ValueError("请只指定一个不超过 64 字的标签。")
            tag = value
    return tag, rating, newer


async def send_text(reply, text):
    for chunk in text_chunks(text):
        await reply.send(chunk)
    await reply.finish()


@cf.assign("recent")
async def handle_codeforces_recent(services: BotServices, reply: Reply, handle: str, count: str = "5"):
    if not re.fullmatch(r"[0-9]{1,2}", count):
        await reply.finish("提交数量须为 1–99 之间的整数。")
    _, msg = await services.cf_problem.get_recent_submissions(handle, int(count))
    await send_text(reply, msg)


@cf.assign("standing")
async def handle_codeforces_standing(services: BotServices, reply: Reply, handle: str, contest_id: str):
    await send_text(reply, await services.standings.codeforces(handle, contest_id))


@cf.assign("logo")
async def handle_codeforces_logo(bot: Bot, services: BotServices, reply: Reply):
    url = services.clients.codeforces.logo_url
    if not reply.supports(bot.adapter.get_name(), Image):
        await reply.finish(url)
    try:
        await reply.finish(Message(Text("[Codeforces] 网站图标"), Image(url)))
    except (DeliveryFailed, UnsupportedContent):
        await reply.finish(url)


@cf.assign("tags")
async def handle_codeforces_tags(services: BotServices, reply: Reply):
    try:
        tags = await services.cf_problem.get_all_tags()
    except Exception:
        await reply.finish("暂无法获取标签列表，请稍后重试。")
    if not tags:
        await reply.finish("暂无法获取标签列表，请稍后重试。")
    msg = "[Codeforces] 题目标签:\n" + ", ".join(tags)
    await reply.finish(msg)


@cf.assign("duel.challenge")
async def handle_codeforces_duel_challenge(
    context: CommandContext,
    services: BotServices,
    reply: Reply,
    arg1: str | None = None,
    arg2: str | None = None,
    arg3: str | None = None,
):
    try:
        tag, rating, newer = problem_filters(arg1, arg2, arg3)
    except ValueError as error:
        await reply.finish(str(error))
    _, msg = await services.cf_duel.challenge(context, rating, tag, newer_only=newer)
    await reply.finish(msg)


@cf.assign("duel.accept")
async def handle_codeforces_duel_accept(
    context: CommandContext, services: BotServices, reply: Reply, pair_code: str
):
    success, msg = await services.cf_duel.accept(context, pair_code)
    await reply.finish(msg)


@cf.assign("duel.finish")
async def handle_codeforces_duel_finish(context: CommandContext, services: BotServices, reply: Reply):
    success, msg = await services.cf_duel.finish(context)
    await reply.finish(msg)


@cf.assign("duel.giveup")
async def handle_codeforces_duel_giveup(context: CommandContext, services: BotServices, reply: Reply):
    success, msg = await services.cf_duel.giveup(context)
    await reply.finish(msg)


@atc.assign("user")
async def handle_atcoder_user(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, handle: str
):
    await send_profile(bot, context, services, reply, "atcoder", handle)


@atc.assign("prob")
async def handle_atcoder_prob(
    context: CommandContext,
    services: BotServices,
    reply: Reply,
    contest_type: str | None = None,
    diff: str | None = None,
):
    # Support either order: /atc prob abc 1200 or /atc prob 1200 abc or /atc prob 1200
    ctype = contest_type
    diff_str = diff
    # Difficulty string can contain digits, e.g. 1200, -800, -800--500, 1200-1600
    if ctype and ctype.lower() not in CONTEST_TYPES:
        if not diff_str:
            diff_str = ctype
            ctype = None
        else:
            # swap
            ctype, diff_str = diff_str, ctype

    try:
        prob = await services.clients.atcoder.pick_problem(ctype, diff_str)
    except ValueError as e:
        await reply.finish(f"参数错误：{e}")
        return
    except Exception:
        await reply.finish("获取 AtCoder 题库数据失败，请稍后重试。")
        return

    if not prob:
        await reply.finish("未找到满足条件的题目，请尝试放宽条件。")
        return

    diff_display = f"\n难度: *{prob['difficulty']}" if prob["difficulty"] is not None else "\n难度: 未评定"
    idx = prob["index"]
    title = prob["title"]
    if idx and title.lower().startswith(f"{idx.lower()}."):
        # title already has prefix like 'A. Problem Name'
        prob_header = title
    elif idx:
        prob_header = f"{idx}. {title}"
    else:
        prob_header = title

    msg = (
        f"[AtCoder] 随机选题\n\n"
        f"{prob_header}\n"
        f"比赛: {prob['contest_id'].upper()}"
        f"{diff_display}\n"
        f"链接: {prob['url']}"
    )
    await reply.finish(msg)


@nk.assign("user")
async def handle_nowcoder_user(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, handle: str
):
    await send_profile(bot, context, services, reply, "nowcoder", handle)


@nk.assign("standing")
async def handle_nowcoder_standing(
    context: CommandContext,
    services: BotServices,
    reply: Reply,
    contest_id: str,
    handle: str | None = None,
):
    await send_text(reply, await services.standings.nowcoder(contest_id, handle))


@nk.assign("standing-name")
async def handle_nowcoder_standing_name(services: BotServices, reply: Reply, handle: str, contest_name: str):
    await send_text(reply, await services.standings.nowcoder(handle, contest_name, by_name=True))
