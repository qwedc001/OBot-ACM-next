# 命令模板与独立 Handler

所有业务 Plugin 使用 `template_command` 声明 Alconna 语法，用 `assign` 将每个子命令绑定到一个独立的异步 handler。禁止在总 handler 内通过 `shlex`、`split`、`argv[0]` 或大段 `if/elif` 选择功能。参数声明、必填与可选参数、枚举取值、引号与嵌套子命令都交给 `nonebot-plugin-alconna`。

## 注册与执行

```python
from arclet.alconna import Args, Subcommand
from framework.catalog import CommandSpec
from framework.integration.commands import template_command
from framework.integration.command_context import BotServices, CommandContext, Reply

board = template_command(
    CommandSpec(
        id="cp.board",
        plugin_id="cp",
        name="board",
        aliases=("board",),
        summary="训练榜单",
        usage="/board bind 配置名；/board today [配置名]",
    ),
    Subcommand("bind", Args["name", str]),
    Subcommand("today", Args["name", str, None]),
    priority=10,
    block=True,
)


@board.assign("bind")
async def handle_board_bind(context: CommandContext, services: BotServices, reply: Reply, name: str):
    await reply.finish(await services.boards.issue(context, name))
```

`/board bind xxxOJ` 只执行 `handle_board_bind`；`name` 由 Alconna 注入。匹配与执行仍在 NoneBot Matcher 中进行，复用其优先级、依赖注入、状态、权限钩子和 finish 控制流，不建立自己的分派引擎。`template_command` 只登记目录元数据、平台规则、上下文状态和统一参数错误处理。

根命令的无子命令入口用 `assign("$main")`，如 `/board` 展示用法。嵌套语法用嵌套 `Subcommand`，如 `user -> name` 配合 `assign("user.name")`。没有参数和子命令的指令也用同一入口和 `$main`，如 ping、whoami、status、一言。

需要沿用中文无空格写法的别名，用 `template_command(..., compact_aliases=("添加", "添加来只"))` 显式声明，由 Alconna 原生 shortcut 处理。标准指令和未声明的别名仍要求参数边界，不全局开启 compact。同一指令内先注册长别名；不同指令有前缀重叠时，用 NoneBot 优先级让具体指令先匹配（如「评论来只」先于「评论」），并测试正常和缺参输入都只进入对应 handler。

参数默认值应同时体现在模板与 handler 签名里。枚举取值使用 `Literal`；带空格的名字用引号，如 `/board user name "Alice Smith" xxxOJ`。不将原始参数全文或解析异常直接回复、写日志，统一返回安全用法提示。模板匹配不能代替业务校验：日期合法性、配置存在性、管理范围等仍由 Service 验证。

主指令未知、子指令未知和参数错误共用 `responses.command_failure` 的「指令匹配失败」提示，均只回显有长度限制的主指令名。已识别主指令时附该指令的正确用法，优先使用声明的示例别名（如 `/cf user 账号标识`）；未知主指令由兜底提供近似候选。参数错误不进入业务 handler，也不再触发第二条兜底回复。

整个错误回复（首句、建议或用法、末尾帮助入口）都由该函数生成，避免不同入口遗漏提示。未知主指令指向 `/help`；已识别的指令指向其帮助，如 `/help cf`。帮助入口沿用本次输入的前缀，并优先使用已声明的示例别名。

子指令拼写错误时，从 Alconna 当前语法节点的名称及别名中选最接近的一项，保留实际匹配到的别名和用户输入的主指令，如 `/cf inf ...` 推荐 `/cf info 账号标识`。只在原生解析报告的失败 token 与该节点一致时建议，遇到参数节点停止；账号和配置名不参加纠错、不回显。参数说明优先复用声明的 usage，其余由 Alconna 格式化。提示不会重新解析执行，不维护第二份子指令表。

## 职责与共享

一个 handler 负责一个功能，只获取已解析的参数、调用 Service/Client、显式 await 发送和结束。允许提取公共流程，比如图片生成进度与发送、帮助消息发送、已知业务错误处理；公共函数不重新检查 action 字符串或选择功能，也不自动发送 handler 返回值。

Service 不接收整条指令字符串，不解析 `/help text` 或 `board bind`，而是接收明确的业务参数，例如 `HelpService.reply(context, query, draw=False)`。Client 保持与指令语法无关。当前指令参数都是纯文本；消息来源扩展直接读取 NoneBot Event 正文，避免依赖平台专用的 UniMessage 事件 ID 转换器。未来添加图片等富媒体入参时须扩展消息来源与相应模板，回复能力仍由 ReplyClient 管理。业务条件、能力检查、场景与权限判断仍允许使用条件语句；需要去掉的是语法分派的条件树。

命令级权限继续由 CommandSpec 声明，帮助与执行共用检查。个人/群配置等业务范围由 Service 重新鉴权，群管身份不会获得普通私聊管理权限。关闭 Alconna 内建帮助、快捷注册及自动输出，避免出现另一套绕过权限过滤的帮助或发送方式。ReplyClient 继续发送文本、图片、Markdown 和按钮；不改用 UniMessage 自动发送。

新增功能必须同步更新当前权限可见的用法、CommandSpec 示例与公开文档，并添加实际 Matcher 测试。测试至少覆盖独立 handler 分派、可选参数、缺失与多余参数、引号、别名、权限拒绝、共享流程的有序发送。不得重新启用自动目录命令、QQ 面板或菜单发布。

帮助插件提供最后执行的原生 `on_message` 兜底（priority=1000）。仅处理发给机器人的、带非空配置前缀的未识别指令，返回「指令匹配失败 <指令>，请检查指令语法后重试。」并建议最多三个近似名称或别名；候选由同一权限检查过滤、按指令去重，不执行候选、不自动注册模块入口。普通聊天、未指向机器人的群消息不触发。回显只保留最多 80 字符的指令名，不回显参数。事件状态中的共享匹配集合记录已执行的框架 Matcher，因此非阻断指令或会话续接也不会误触发兜底；已有参数错误、权限拒绝、执行异常保持原来的反馈。

## 当前模块

- contests：近日列表、recent、today、detail 各有独立 handler；中文今日比赛别名入口复用同一个列表发送流程。
- board：bind、confirm、unbind、list、version、push.on、push.off、push.status、push.test、starred、today、yesterday、history、verdict、user.id、user.name 各有独立 handler。
- debug：根帮助、markdown、button 独立。
- help：默认图片、text、render 独立；显示参数不再在 HelpService 中解析。
- maintenance：ping、whoami、whoisthis、status 各自 `$main`。
- fun：hitokoto 的 `$main`；后续功能各自声明语法与 handler。

低层 `command` 仅保留 NoneBot 原生 command/prefix/keyword 注册，用于原生控制流和集成验证；业务模块统一采用 `template_command`。两者共用相同的 CommandSpec、权限、上下文和耗时记录，不引入另一套调度器。
提及用户参数使用原生 Event，经 `Platform.mentioned_users` 转成通用身份对象；不要把昵称或显示 ID 当作稳定身份。whoisthis 使用独立 `$main` handler 读取提及目标，无提及时尝试 `Platform.reply_author` 返回的原生引用作者。缺少稳定身份时返回明确提示，不修改现有 TextCommandSource，也不把适配器消息类型引入通用 Plugin。

## 会话中的功能开关

以下三个环境设置默认均为空。会话键使用平台、机器人、会话类型和会话标识组成的完整 `SceneRef.key`，与群名或昵称无关。示例中的标识均为占位值。

```dotenv
OBOT_GAME_EXCLUDED_SCENES={"qq:example:group:study":"本群学习时段暂停游戏。"}
OBOT_BOARD_EXCLUDED_SCENES=["qq:example:group:study","qq:example:c2c:guest"]
OBOT_IGNORED_UNKNOWN_COMMANDS=["/otherbot","!otherbot"]
```

游戏设置的值是拒绝时返回的短提示，留空使用默认文案。榜单设置覆盖训练榜单、题数排名及这些入口的别名，并暂停对应会话的定时推送，保留原绑定和订阅。会话开关对群管、超管同样生效，帮助与执行共用检查。不同群、其他机器人和个人聊天分别配置。

忽略列表只检查未匹配到指令的消息，按包含前缀的完整首词精确匹配，保留大小写。上述示例会忽略 `/otherbot ping`，仍会提示 `/otherbot2`。已经登记的指令、语法错误和权限提示照常处理。
