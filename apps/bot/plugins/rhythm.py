"""Local Best50 reading, score calculations and opt-in version metadata."""

from arclet.alconna import Args, Subcommand
from nonebot.adapters import Bot, Event
from nonebot.plugin import PluginMetadata

from framework.catalog import CommandDirectory, CommandSpec, catalog
from framework.integration.command_context import BotServices, Reply
from framework.integration.commands import template_command
from framework.integration.platforms import get_platform

__plugin_meta__ = PluginMetadata(
    name="音游工具",
    description="Best50 成绩图识别、单曲换算及版本信息",
    usage="/arcb50；/arcb50 score 10.1 10000000 PM；/arcapk",
    type="application",
)
catalog.register_directory(CommandDirectory(("game", "rhythm"), "音游工具"))

best50 = template_command(
    CommandSpec(
        id="game.rhythm.best50",
        plugin_id="game",
        directory=("game", "rhythm"),
        name="best50",
        aliases=("arcb50",),
        example_alias="arcb50",
        summary="附 Yurisaki Best50 原图换算 B30，或计算单曲 Potential",
        usage="/arcb50；/arcb50 score <定数> <分数> <TL|NC|HC|EC|FR|PM>",
        examples=("/arcb50", "/arcb50 score 10.1 10000000 PM"),
    ),
    Subcommand(
        "score",
        Args["constant", r"re:[0-9]{1,2}(?:\.[0-9])?"]["score", r"re:[0-9]{1,8}"][
            "clear", r"re:(?i:TL|NC|HC|EC|FR|PM)"
        ],
    ),
    priority=10,
    block=True,
)
version = template_command(
    CommandSpec(
        id="game.rhythm.version",
        plugin_id="game",
        directory=("game", "rhythm"),
        name="version",
        aliases=("arcapk", "616sb", "guymygo"),
        example_alias="arcapk",
        summary="查询管理员配置的版本号，不提供安装包",
        examples=("/arcapk",),
    ),
    priority=10,
    block=True,
)


@best50.assign("$main")
async def read_sheet(bot: Bot, event: Event, services: BotServices, reply: Reply):
    platform = get_platform(bot)
    images = platform.image_attachments(event) or platform.reply_image_attachments(event)
    if reason := services.rhythm.check(images):
        await reply.finish(reason)
    await reply.send("[六字游戏] 正在本地识别 Best50 成绩图，请稍等。")
    await reply.finish(await services.rhythm.recognize(images[0]))


@best50.assign("score")
async def single(services: BotServices, reply: Reply, constant: str, score: str, clear: str):
    await reply.finish(services.rhythm.single(float(constant), int(score), clear))


@version.assign("$main")
async def check_version(services: BotServices, reply: Reply):
    await reply.finish(await services.rhythm.version())
