"""Local media tools with native matcher permissions and explicit delivery."""

from arclet.alconna import Args, StrMulti
from nonebot.adapters import Bot
from nonebot.plugin import PluginMetadata

from framework.catalog import CommandDirectory, CommandSpec, catalog
from framework.clients.reply import DeliveryFailed, UnsupportedContent
from framework.contracts import SceneKind
from framework.integration.command_context import BotServices, CommandContext, Reply
from framework.integration.commands import template_command
from framework.messages import Voice

__plugin_meta__ = PluginMetadata(
    name="媒体工具",
    description="个人图片镜像和本地语音拼接",
    usage="/trans l 3，/hzys 你好",
    type="application",
    supported_adapters=None,
)

catalog.register_directory(CommandDirectory(("media",), "媒体工具"))
transform = template_command(
    CommandSpec(
        "media.transform",
        "media",
        "transform",
        "为后续回复设置镜像，i 恢复原图，l/r/t/b 对应左右上下",
        aliases=("trans", "transform", "img_transform"),
        example_alias="trans",
        usage="/trans <方向> <次数 1–999>",
        examples=("/trans l 3", "/trans i 1"),
    ),
    Args["direction", str]["count", r"re:[0-9]{1,3}"],
    priority=10,
    block=True,
)
speech = template_command(
    CommandSpec(
        "media.speech",
        "media",
        "speech",
        "使用本地授权语音片段朗读，最多 80 字",
        aliases=("hzys", "hzls", "活字印刷", "活字乱刷"),
        example_alias="hzys",
        scopes=frozenset({SceneKind.C2C, SceneKind.GROUP}),
        usage="/hzys <文本>",
        examples=("/hzys 你好",),
    ),
    Args["text", StrMulti, ""],
    priority=10,
    block=True,
)


@transform.assign("$main")
async def transform_handler(
    context: CommandContext, services: BotServices, reply: Reply, direction: str, count: str
):
    await reply.finish(services.media.configure(context.actor, direction, int(count)))


@speech.assign("$main")
async def speech_handler(
    bot: Bot, context: CommandContext, services: BotServices, reply: Reply, text: str = ""
):
    if context.scene.kind not in (SceneKind.C2C, SceneKind.GROUP) or not reply.supports(
        bot.adapter.get_name(), Voice
    ):
        await reply.finish("当前会话不支持发送语音。")
    result = await services.media.speak(text)
    if isinstance(result, str):
        await reply.finish(result)
    try:
        await reply.finish(result, at_sender=False)
    except (DeliveryFailed, UnsupportedContent):
        await reply.finish("语音发送失败，请稍后重试。")
