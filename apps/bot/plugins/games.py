"""Public turn-based games in the current conversation."""

from arclet.alconna import Args, Arparma, ArparmaBehavior, Subcommand
from nonebot.adapters import Bot
from nonebot.plugin import PluginMetadata

from framework.catalog import CommandDirectory, CommandSpec, catalog
from framework.integration.command_context import BotServices, CommandContext, Reply
from framework.integration.commands import template_command
from framework.messages import Image

__plugin_meta__ = PluginMetadata(
    name="互动游戏",
    description="区间猜数字、1A2B 和方块花圃",
    usage="/guess；/1a2b；/tt",
    type="application",
)
catalog.register_directory(CommandDirectory(("game",), "互动游戏"))


class SingleTurn(ArparmaBehavior):
    def operate(self, interface: Arparma):
        if len(interface.subcommands) > 1 or (interface.subcommands and interface.main_args):
            interface.behave_fail("每条消息只能操作一次。")


_single_turn = SingleTurn()


def game(name, aliases, summary, usage, examples, *patterns):
    return template_command(
        CommandSpec(
            id=f"game.{name}",
            plugin_id="game",
            name=name,
            summary=summary,
            aliases=aliases,
            example_alias=aliases[0],
            usage=usage,
            examples=examples,
        ),
        _single_turn,
        *patterns,
        Subcommand("stop", alias=("end", "finish", "结束")),
        priority=10,
        block=True,
    )


interval = game(
    "interval",
    ("guess", "猜数字", "区间猜数字", "interval"),
    "在逐步缩小的闭区间猜数字，空参数开始或查看范围",
    "/guess [数字|stop]",
    ("/guess", "/guess 12345", "/guess stop"),
    Args["number?", r"re:[0-9]{1,5}"],
)
code = game(
    "1a2b",
    ("1a2b", "1a2b猜数字", "ab"),
    "猜 4–6 位各不相同、首位非零的数字，A 表示位置正确，B 表示数字正确但位置不对",
    "/1a2b [数字|stop]",
    ("/1a2b", "/1a2b 1234", "/1a2b stop"),
    Args["digits?", r"re:[0-9]{1,6}"],
)
garden = game(
    "garden",
    ("tt", "方块花圃", "tetris", "tetris-project", "俄罗斯方块"),
    "方块花圃，旋转后从指定列种植，凑满 2×2 花圃得分，撤销扣 5 分",
    "/tt [宽度 16–24]；/tt <顺时针旋转次数> <起始列>；/tt now|undo|stop",
    ("/tt 16", "/tt 0 1", "/tt now", "/tt undo"),
    Args["first?", r"re:[0-9]{1,2}"]["column?", r"re:[0-9]{1,2}"],
    Subcommand("now", alias=("cur", "current", "map")),
    Subcommand("undo", alias=("retract", "back")),
)


async def send_board(bot, context, reply, games, turn):
    async with games.delivery(context, turn):
        message = await games.present(context, turn, images=reply.supports(bot.adapter.get_name(), Image))
        await reply.finish(message)


@interval.assign("number")
async def guess_interval(context: CommandContext, services: BotServices, reply: Reply, number: str):
    await reply.finish(services.games.guess_interval(context, int(number)).caption)


@interval.assign("$main")
async def start_interval(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(services.games.start_interval(context).caption)


@interval.assign("stop")
async def stop_interval(context: CommandContext, services: BotServices, reply: Reply):
    await reply.finish(services.games.stop_interval(context).caption)


@code.assign("digits")
async def guess_code(bot: Bot, context: CommandContext, services: BotServices, reply: Reply, digits: str):
    await send_board(bot, context, reply, services.games, services.games.guess_code(context, digits))


@code.assign("$main")
async def start_code(bot: Bot, context: CommandContext, services: BotServices, reply: Reply):
    await send_board(bot, context, reply, services.games, services.games.start_code(context))


@code.assign("stop")
async def stop_code(bot: Bot, context: CommandContext, services: BotServices, reply: Reply):
    await send_board(bot, context, reply, services.games, services.games.stop_code(context))


@garden.assign("column")
async def plant(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, first: str, column: str
):
    turn = services.games.plant(context, int(first), int(column))
    await send_board(bot, context, reply, services.games, turn)


@garden.assign("$main")
async def start_garden(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, first: str = "24"
):
    await send_board(bot, context, reply, services.games, services.games.start_garden(context, int(first)))


@garden.assign("now")
async def show_garden(bot: Bot, context: CommandContext, services: BotServices, reply: Reply):
    await send_board(bot, context, reply, services.games, services.games.show_garden(context))


@garden.assign("undo")
async def undo(bot: Bot, context: CommandContext, services: BotServices, reply: Reply):
    await send_board(bot, context, reply, services.games, services.games.undo(context))


@garden.assign("stop")
async def stop_garden(bot: Bot, context: CommandContext, services: BotServices, reply: Reply):
    await send_board(bot, context, reply, services.games, services.games.stop_garden(context))
