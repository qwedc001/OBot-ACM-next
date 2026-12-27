"""Public version and external availability. Local diagnostics stay in maintenance."""

from nonebot.adapters import Bot
from nonebot.plugin import PluginMetadata

from framework.catalog import CommandDirectory, CommandSpec, catalog
from framework.integration.command_context import BotServices, CommandContext, Reply
from framework.integration.commands import template_command
from framework.messages import Image

__plugin_meta__ = PluginMetadata(
    name="公开信息",
    description="查看 OBot 应用版本和外部服务监测结果",
    usage="/about 或 /uptime",
    type="application",
    supported_adapters=None,
)
catalog.register_directory(CommandDirectory(("info",), "公开信息"))

about = template_command(
    CommandSpec(
        "info.about",
        "info",
        "about",
        "查看 OBot 版本和本会话的公开指令",
        aliases=("about", "api", "版本", "关于"),
        example_alias="about",
        examples=("/about",),
    ),
    priority=10,
    block=True,
)
uptime = template_command(
    CommandSpec(
        "info.uptime",
        "info",
        "uptime",
        "查看外部服务的公开监测结果",
        aliases=("uptime", "alive"),
        example_alias="uptime",
        examples=("/uptime",),
    ),
    priority=10,
    block=True,
)


async def send_pages(reply, pages):
    for page in pages:
        await reply.send(page)
    await reply.finish()


@about.assign("$main")
async def handle_about(bot: Bot, context: CommandContext, services: BotServices, reply: Reply):
    pages = await services.info.about(context, image_available=reply.supports(bot.adapter.get_name(), Image))
    await send_pages(reply, pages)


@uptime.assign("$main")
async def handle_uptime(bot: Bot, context: CommandContext, services: BotServices, reply: Reply):
    pages = await services.info.external_status(
        context, image_available=reply.supports(bot.adapter.get_name(), Image)
    )
    await send_pages(reply, pages)
