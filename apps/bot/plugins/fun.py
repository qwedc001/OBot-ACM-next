"""Small public tools for everyday chat."""

from typing import Literal

from arclet.alconna import Args, StrMulti, Subcommand
from nonebot.adapters import Bot, Event
from nonebot.plugin import PluginMetadata

from framework.catalog import CommandDirectory, CommandSpec, catalog
from framework.clients.atcoder import CONTEST_TYPES
from framework.clients.reply import DeliveryFailed, UnsupportedContent
from framework.integration.command_context import BotServices, CommandContext, Reply
from framework.integration.commands import template_command
from framework.messages import Image
from framework.responses import text_chunks
from framework.services.cards import CardReply

__plugin_meta__ = PluginMetadata(
    name="趣味工具",
    description="一言、随机选择与抽题、答案之书、色卡、二维码和菜谱",
    usage="/hitokoto；/选择茶还是咖啡；/打乱 这是一句话；/rand；/答案之书 问题",
    type="application",
    supported_adapters=None,
)

catalog.register_directory(CommandDirectory(("fun",), "趣味工具"))


def tool(name, summary, aliases, *patterns, compact_aliases=(), **metadata):
    return template_command(
        CommandSpec(
            id=f"fun.{name}",
            plugin_id="fun",
            name=name,
            aliases=aliases,
            example_alias=aliases[0],
            summary=summary,
            **metadata,
        ),
        *patterns,
        compact_aliases=compact_aliases,
        priority=10,
        block=True,
    )


hitokoto = tool(
    "hitokoto",
    "随机获取一言，附作者与出处",
    ("hitokoto", "一言", "来句", "来一句", "来句话", "来一句话"),
    menu_label="随机一言",
    examples=("/hitokoto",),
)
choose = tool(
    "choose",
    "用“还是”、中文或英文逗号分隔至少两个选项，共不超过 500 字",
    ("选择",),
    Args["options", StrMulti],
    compact_aliases=("选择",),
    usage="/选择 <选项一还是选项二>",
    examples=("/选择茶还是咖啡", "/选择 春，夏，秋，冬"),
)
shuffle = tool(
    "shuffle",
    "打乱一段不超过 500 字的文本，含空格时加引号",
    ("shuffle", "打乱"),
    Args["content", str],
    usage="/shuffle <文本>",
    examples=('/shuffle "hello world"',),
)
dazs = tool(
    "dazs",
    "从答案之书中随机抽取一句建议，仅供娱乐",
    ("dazs", "答案之书"),
    Args["question", StrMulti, ""],
    usage="/dazs [问题]",
    examples=("/dazs 今天适合刷题吗",),
)


_DIFFICULTY = r"[+-]?[0-9]{1,5}(?:-(?:[+-]?[0-9]{1,5})?)?"
_ATC_FILTER = rf"re:(?i:{'|'.join(CONTEST_TYPES)}|{_DIFFICULTY})"
_INTEGER = r"re:[+-]?[0-9]{1,10}"
rand_spec = CommandSpec(
    id="fun.rand",
    plugin_id="fun",
    name="rand",
    aliases=("rand",),
    example_alias="rand",
    summary="抽整数、排列、一言、色卡或竞赛题",
    usage=(
        "/rand num|int <下界> <上界>（均在 ±10 亿内）\n"
        "/rand seq <长度 1–500>\n"
        "/rand color [zh|jp]\n"
        "/rand word|hitokoto|sentence\n"
        "/rand cf <标签或 all> [难度或区间] [new]\n"
        "/rand atc <比赛类型> [难度或区间]"
    ),
    examples=(
        "/rand num 1 100",
        "/rand color jp",
        "/rand seq 10",
        "/rand cf dp 1400-1600 new",
        "/rand atc abc 800",
    ),
)
rand = template_command(
    rand_spec,
    Subcommand("num", Args["first", _INTEGER]["second", _INTEGER], alias=("int",)),
    Subcommand("color", Args["scheme", str, ""]),
    Subcommand("seq", Args["size", _INTEGER]),
    Subcommand("word", alias=("hitokoto", "sentence")),
    Subcommand(
        "cf",
        Args["tag", r"re:[a-zA-Z0-9*][a-zA-Z0-9* -]{0,63}"]["rating?", r"re:[0-9]{3,4}(?:-[0-9]{3,4})?"][
            "newer?", Literal["new"]
        ],
    ),
    Subcommand(
        "atc",
        Args["contest_type", _ATC_FILTER]["diff?", _ATC_FILTER],
    ),
    priority=10,
    block=True,
)


async def send_text(reply: Reply, text: str) -> None:
    for chunk in text_chunks(text):
        await reply.send(chunk)
    await reply.finish()


@hitokoto.assign("$main")
async def hitokoto_handler(services: BotServices, reply: Reply) -> None:
    await send_text(reply, await services.hitokoto.random())


@choose.assign("$main")
async def choose_handler(services: BotServices, reply: Reply, options: str) -> None:
    await reply.finish(await services.fun.choose(options))


@shuffle.assign("$main")
async def shuffle_handler(services: BotServices, reply: Reply, content: str) -> None:
    await reply.finish(await services.fun.shuffle(content))


@dazs.assign("$main")
async def dazs_handler(services: BotServices, reply: Reply, question: str = "") -> None:
    await reply.finish(await services.fun.answer(question))


@rand.assign("$main")
async def rand_help(reply: Reply) -> None:
    await reply.finish(catalog.command_help(rand_spec))


@rand.assign("num")
async def rand_number(services: BotServices, reply: Reply, first: str, second: str) -> None:
    await reply.finish(await services.fun.integer(int(first), int(second)))


@rand.assign("seq")
async def rand_sequence(services: BotServices, reply: Reply, size: str) -> None:
    await send_text(reply, await services.fun.sequence(int(size)))


@rand.assign("word")
async def rand_word(services: BotServices, reply: Reply) -> None:
    await send_text(reply, await services.hitokoto.random())


@rand.assign("cf")
async def rand_cf(
    services: BotServices, reply: Reply, tag: str, rating: str | None = None, newer: str | None = None
) -> None:
    _, message, _ = await services.cf_problem.pick_problem(
        tag=tag, rating_range=rating, newer_only=newer is not None
    )
    await reply.finish(message)


@rand.assign("atc")
async def rand_atc(services: BotServices, reply: Reply, contest_type: str, diff: str | None = None) -> None:
    await reply.finish(await services.atcoder_problem.pick(contest_type, diff, require_type=True))


def fixed_reply(name: str, alias: str, response: str) -> None:
    matcher = tool(name, "趣味问候", (alias,), examples=(f"/{alias}",))

    @matcher.assign("$main")
    async def greet(reply: Reply) -> None:
        await reply.finish(response)


fixed_reply("alive", "活着吗", "你猜捏")
fixed_reply("seems", "似了吗", "？")
fixed_reply("dead", "死了吗", "？？？")


color = tool(
    "color",
    "随机查看中日传统色的色卡、色值与配色链接",
    ("color", "颜色", "色", "来个颜色", "来个色卡", "色卡"),
    Args["scheme", str, ""],
    usage="/color [zh|jp]",
    examples=("/color", "/色卡 jp"),
)
qr = tool(
    "qr",
    "把文本生成二维码，最多 1024 个 UTF-8 字节",
    ("qr", "qrcode", "二维码", "码"),
    Args["content", StrMulti, ""],
    usage="/qr <文本>",
    examples=("/qr https://example.org",),
)
cook = tool(
    "cook",
    "随机选菜或按菜名查找，多个结果按序号选择",
    ("cook", "来道菜", "做菜", "菜", "饿了", "我饿了"),
    Args["query", StrMulti, ""],
    usage="/cook [菜名] [序号]",
    examples=("/cook", "/做菜 鸡蛋 2"),
)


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
    for chunk in text_chunks(result.text):
        await reply.send(chunk)
    await reply.finish()


def can_draw(bot, reply):
    return reply.supports(bot.adapter.get_name(), Image)


@color.assign("$main")
async def color_handler(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, scheme: str = ""
):
    await send_cards(reply, await services.cards.color(context.actor, scheme, images=can_draw(bot, reply)))


@rand.assign("color")
async def random_color(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, scheme: str = ""
):
    await send_cards(reply, await services.cards.color(context.actor, scheme, images=can_draw(bot, reply)))


@qr.assign("$main")
async def qr_handler(bot: Bot, event: Event, context: CommandContext, services: BotServices, reply: Reply):
    # Preserve payload quotes, interior whitespace and newlines after Alconna has matched the command.
    parts = event.get_plaintext().strip().split(maxsplit=1)
    content = parts[1] if len(parts) > 1 else ""
    await send_cards(reply, await services.cards.qr(context.actor, content, images=can_draw(bot, reply)))


@cook.assign("$main")
async def cook_handler(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, query: str = ""
):
    await send_cards(reply, await services.cards.cook(context.actor, query, images=can_draw(bot, reply)))
