# 指令速查与旧写法对照

群里先点名机器人，私聊直接发送。用 `/help` 看图片帮助，`/help text` 看文字，`/help cf` 看当前角色可用的入口。尖括号表示必填，方括号表示可省，竖线分隔可选值。输入时不带括号。多个词组成一个参数时使用半角双引号，例如 `/board user name "Alice Smith" demo`。

**先看当前机器人的 `/help`。** 下表对比 0.17.0 主线和迁移版。首列带 † 的整行只适用于迁移版。已有入口的新增别名、动作或参数会单独注明“迁移版”。例如主线用 `/board user id 42`、`/help` 和 `/cpc Alice`，迁移版还可用 `/user id 42`、`/instruction` 和 `/cpcfind Alice`。已支持的旧名和完整路径继续保留，暂无停用日期，权限要求不变。

## 常用写法与变化

- 默认前缀是 `/`，如平台另有配置可用 `!` 等。建议按表中大小写输入。迁移版兼容首词的英文大小写，例如 `/RAND num 1 1` 推荐写成 `/rand num 1 1`。动作按表中拼写，账号、文件名、正文和分支名保留大小写。
- `/contest` 默认查近日，`/contest today` 查今日。用 `all`、`cf`、`atc`、`nk` 或 `manual` 筛选来源，例如 `/contest recent cf` 和 `/今日比赛 cf`。
- 迁移版的 `/比赛 Cup 2`、`/contest Cup 2` 和 `/近日比赛 Cup 2` 都会选中近日第 2 个匹配项。多词名称或动作同名词加双引号，例如 `/比赛 "today" 2`。限定今日可用 `/今日比赛 "Example Round" 2`。序号为 1–5，按当前列表计算。跨日期查询用 `/contest detail "recent"` 或 `/contest detail "Example Round"`。用回复中的标识精确定位，例如 `/contest detail cf:1234`。
- `/cpc "Alice Smith" "Example School"` 按姓名和学校查战绩。牛客按编号用 `/nk standing 98765 Alice`，迁移版按名称用 `/nk standing-name Alice "Example Round"`，纯数字用户名也适用后一种。`/cf bind 用户名` 发起绑定，`/cf bind` 验证。对战用 `/cf duel challenge 1600 math`。仅迁移版可在难度和标签后加 `new`，例如 `/cf duel challenge 1600 math new`。这一限制只针对对战，主线的 `/cf prob` 已支持 `new`。接受挑战时把 `/cf duel accept A1B2C3` 中的六位示例码换成实际配对码。对战开始后 `giveup` 和 `cancel` 都可能判负并影响积分。
- 主线使用 `/board user id 42` 或 `/board user name "Alice Smith" demo` 查询榜单用户。迁移版可将 `/board user` 简写为 `/user` 或 `/用户`，仍需继续写 `id` 或 `name`。迁移版的 `/题数排名`、`/题数排行`、`/训练榜单` 推荐写成 `/board rank 20 demo`，人数可填 5–100，默认 20。个人榜单只在私聊管理，群榜单的绑定、原群确认、解绑、推送和打星设置需相应管理权限。`/board push test` 会实际发送测试榜单。
- 选择和图库保留紧凑中文输入，例如 `/选择茶还是咖啡`、`/来只cats`。支持紧凑的前缀有 `选择`、`来只`、`预览来只`、`预览`、`添加来只`、`添加`、`点赞来只`、`喜欢来只`、`爱来只`、`评论`、`回复`、`评论来只`、`回复来只`。英文入口留空格，`/previewcats` 改为 `/preview cats`。群库上传请附图并明确写 `/添加来只 group:cats`。查询具体图片优先用 `/预览来只 cats 图片ID前缀`。
- 迁移版可以按关键词的候选顺序取图。例如 `/来只 cats 开心 2` 选择第二项，省略编号取第一项。编号从 1 开始，最多列入前五项。要搜索末尾含数字的完整文字，可用 `/来只 cats "周末 2"`。候选编号与预览里的图片 ID 前缀分别使用。
- `/guess`、`/1a2b` 开局或查看进度，继续猜用 `/guess 12345`，1A2B 按当局题目输入 4–6 位不同数字，例如四位局用 `/1a2b 1234`。旧方块入口现为花圃游戏，`/tt 16` 开局，`/tt 0 1` 从第一列种植。`晚安`、`睡觉`、`睡觉去了` 无前缀且仅完整匹配。需要附加参数时用 `/sleep mc` 或 `/sleep joking`。普通聊天和复读仅在平台投递相应事件时生效。
- 语音依赖本地授权素材，音游识别需要图片和识别能力。旧版安装包入口只查版本。菜单不自动注册，命令可用性不由菜单决定。

## 目录与常用参数

- 帮助目录有 `cp`、`fun`、`fun.mc`、`fun.pickone`、`game`、`game.rhythm`、`info`、`maintenance`、`media`。例如 `/help text game.rhythm`。旧拼写 `/help maintainence` 仍可查询 `/help maintenance`，目录本身不能作为动作执行。
- 主线 `/atc prob` 支持 `abc`、`arc`、`agc` 和 `all`。推荐先写比赛类型，如 `/atc prob abc 900`，也兼容 `/atc prob 900 abc`。迁移版新增 `common`、`ahc` 和 `sp`，并增加 `/rand atc` 入口，例如 `/rand atc abc 900` 或 `/rand atc 900 abc`。
- `/color` 和 `/rand color` 默认使用中国传统色。`zh` 也可以写成 `cn`、`chi`、`chinese`、`chinese-traditional`、`中`、`中国`、`中国传统`、`中国色`、`中国传统色`、`中国传统颜色`。`jp` 也可以写成 `ja`、`japanese`、`rb`、`nippon`、`nippon-traditional`、`日`、`日本`、`日本传统`、`日本色`、`日本传统色`、`日本传统颜色`。色系名忽略英文大小写，连字符可写成下划线。
- 主线用评测短代码，例如 `/board verdict TLE demo`。可选 `AC`、`WA`、`TLE`、`MLE`、`OLE`、`RE`、`CE`、`SE`、`FE`、`HKD`。迁移版另支持英文全称，多词需加引号，如 `/board verdict "Time Limit Exceeded" demo`。仅迁移版兼容旧代码 `RJ`（`WA`）、`TE`（`TLE`）、`ME`（`MLE`）、`OE`（`OLE`）、`HK` 和 `HC`（`HKD`）。
- `/比赛推送` 由超管管理当前会话的今日比赛订阅，`/board push` 按榜单管理权限操作。二者分开配置。
- **动作后按参数位置解释。** `/board push on off` 表示给名为 `off` 的配置开启推送。需要关闭请用 `/board push off [配置名]`。同样，`/update test restore` 会请求测试名为 `restore` 的分支。恢复备份请单独执行 `/update restore`。

## 不再直接执行的旧操作

| 旧写法 | 过渡方式与原因 |
| --- | --- |
| `/配置重载`、`/reload_conf` | 应用配置由超管确认后执行 `/git restart`。宿主和守护进程的环境由服务器管理员维护，不把重载自动映射成重启。 |
| `/实例ID`、`/inst_id`、`/pause_inst`、`/resume_inst` | 实例定位和启停改由服务器服务管理器负责，停机后机器人无法从聊天唤醒。 |
| `/git submodule`、`/git plugin`、`/git module` | 子模块固定到版本。提交更新的引用后，通过完整测试分支验证。 |
| `/git stash`、`/git put`、`/git lay` | 本地改动交给开发工作树管理，聊天不接受任意 Git 操作。 |
| 同条消息拼接两个动作，例如 `/git pull restart` | 整条拒绝。请逐条执行并确认上一条结果，避免误更新、解绑或重复推送。 |

## 按模块查找

动作表中的首词可以替换成入口表的同义名称，迁移版的榜单快捷入口已经包含对应动作。`/git pull` 与直接发送 `/update` 都会部署稳定版，`/update restore` 会恢复测试前的代码和数据，均只允许超管在确认后操作。

### 帮助、身份与面板

| 推荐入口 | 同样可用的完整路径和旧名 | 场景与权限 | 功能 |
| --- | --- | --- | --- |
| `/debug` | — | 超管 | 测试 Markdown 排版或按钮交互 |
| `/help` | `/帮助`、`/helps`<br>迁移版另有 `/instruction`、`/instructions` | 公开 | 查看当前可用指令及用法，默认返回图片 |
| `/whoami` | `/maintenance.whoami`、`/我的身份`<br>迁移版另有 `/我的ID`、`/my_id`、`/对话场景ID`、`/chat_scene_id` | 公开 | 查看自己的机器人身份与当前对话场景 |
| `/ping` | `/maintenance.ping` | 超管 | 检查机器人是否能够回复 |
| `/status` | `/maintenance.status` | 超管 | 查看本机机器人进程和任务队列状态 |
| `/whoisthis [@用户]` | `/maintenance.whoisthis` | 超管，群聊或频道 | 提及一位用户或引用其消息，查看对方身份 |
| `/dashboard` | `/面板` | 私聊公开，群内限群管 | 群管理员可在本群申请，登录链接只发私聊。聊天超管的网页权限需单独登记 |
| `/dashboard-verify <验证码>` | — | 本群群管 | 验证本群网页管理权限，验证码由网页提供 |
| `/about` † | `/info.about`、`/api`、`/版本`、`/关于` | 公开 | 查看 OBot 版本和本会话的公开指令 |
| `/uptime` † | `/info.uptime`、`/alive` | 公开 | 查看外部服务的公开监测结果 |

| 推荐动作 | 等价动作或快捷入口（保留原参数） |
| --- | --- |
| `/debug markdown` | `/debug MARKDOWN` |
| `/debug button` | `/debug BUTTON` |
| `/help text [模块或指令]` | `/help T`、`/help TEXT`、`/help t`、`/help 文字` |
| `/help render [模块或指令]` | `/help D`、`/help DRAW`、`/help R`、`/help RENDER`、`/help d`、`/help draw`、`/help r` |

### 比赛、账号与训练榜单

| 推荐入口 | 同样可用的完整路径和旧名 | 场景与权限 | 功能 |
| --- | --- | --- | --- |
| `/atc` | `/cp.atc`、`/atcoder` | 公开 | AtCoder 公开账号、比赛和竞赛工具 |
| `/board` | `/cp.board` | 公开，管理需授权 | 管理 HydroOJ 绑定并生成训练榜单，不带参数查看子指令 |
| `/cf` | `/cp.cf`、`/codeforces` | 公开 | Codeforces 公开账号、比赛和竞赛工具 |
| `/contest` | `/cp.contest`、`/contests`、`/比赛`、`/近日比赛`、`/最近的比赛` | 公开 | 查询今日、近日比赛或单场详情，默认返回图片 |
| `/导入比赛 <平台> <简称> <名称> <北京时间YYMMDDhhmmss> <时长秒> [补充信息]` † | `/cp.contest_import`、`/contest-import` | 超管 | 提交手动比赛，需在工作台审核并下发 |
| `/比赛推送 [on\|off\|status]` † | `/cp.contest_push`、`/contest-push` | 超管 | 管理本会话的今日比赛推送，每天北京时间 09:00 |
| `/cpc <姓名> [学校]` | `/cp.cpc`、`/cpcfinder`、`/xcpc`、`/xcpcfinder`<br>迁移版另有 `/cpcfind`、`/xcpcfind`、`/cpcfd`、`/xcpcfd`、`/acm`、`/icpc`、`/ccpc`、`/大学生程序设计竞赛` | 公开 | 查询 XCPC 选手档案、奖牌与高校战绩 |
| `/nk` | `/cp.nk`、`/nc`、`/nowcoder` | 公开 | 牛客 公开账号、比赛和竞赛工具 |
| `/oier <姓名> [姓名2] [姓名3]` † | `/cp.oier`、`/oierdb`、`/oidb`、`/oi`、`/oifinder`、`/oifind`、`/oifd`、`/OI选手`、`/信息学奥赛` | 公开 | 查询 OI 选手档案与获奖，最多三人 |
| `/board rank [人数 [配置名]]` † | `/cp.rank`、`/题数排名`、`/题数排行`、`/训练榜单` | 公开 | 查询训练榜单过题数排名（同 /board rank） |
| `/今日比赛 [来源]`<br>迁移版另有 `/今日比赛 <关键词> [序号]` | `/cp.today_contests`、`/今天比赛`、`/今天的比赛`、`/今日的比赛` | 公开 | 查询今日进行的比赛，包含跨日比赛 |

| 推荐动作 | 等价动作或快捷入口（保留原参数） |
| --- | --- |
| `/atc user <账号>` | `/atc card`、`/atc id`、`/atc identity`、`/atc info` |
| `/atc contest` † | `/atc contests` |
| `/atc prob [比赛类型] [难度]` | `/atc pick`、`/atc problem` |
| `/board bind <配置名>` | — |
| `/board confirm <配置名>` | — |
| `/board unbind <配置名>` | — |
| `/board list` | — |
| `/board version` | — |
| `/board rank [人数 [配置名]]` † | `/题数排名`、`/题数排行`、`/训练榜单` |
| `/board push on [配置名]` | — |
| `/board push off [配置名]` | — |
| `/board push status [配置名]` | — |
| `/board push test [配置名]` | — |
| `/board starred [on\|off\|toggle] [配置名]` | — |
| `/board today [配置名]` | 迁移版另有 `/今日题数`、`/today` |
| `/board yesterday [配置名]` | 迁移版另有 `/昨日总榜`、`/yesterday`、`/full` |
| `/board history <YYYY-MM-DD> [配置名]` | 迁移版另有 `/往期总榜`、`/往日总榜`、`/history` |
| `/board verdict <评测结果> [配置名]` | 迁移版另有 `/评测榜单`、`/verdict` |
| `/board user id <用户ID> [配置名]` | 迁移版另有 `/用户 id`、`/user id` |
| `/board user name <用户名> [配置名]` | 迁移版另有 `/用户 name`、`/user name` |
| `/cf user <账号>` | `/cf card`、`/cf id`、`/cf identity`、`/cf info` |
| `/cf contest` † | `/cf contests` |
| `/cf bind [账号]` | — |
| `/cf unbind` | — |
| `/cf prob [标签] [难度] [new]` | `/cf pick`、`/cf problem` |
| `/cf recent <账号> [数量]` | — |
| `/cf logo` † | `/cf icon` |
| `/cf standing <账号> <比赛ID>` † | `/cf stand`、`/cf standings`、`/cf status` |
| `/cf tags` | `/cf tag` |
| `/cf duel challenge [难度] [标签]` | `/cf duel start`，迁移版两种写法都可追加 `new` |
| `/cf duel accept <配对码>` | — |
| `/cf duel finish` | — |
| `/cf duel giveup` | `/cf duel cancel` |
| `/contest <关键词> [序号]` † | `/比赛`、`/近日比赛`、`/最近的比赛`、`/contests` 同样支持关键词和序号 |
| `/contest recent [来源]` | — |
| `/contest today [来源]` | — |
| `/contest detail <关键词或标识>` | — |
| `/cpc school <学校>` | `/cpc sch`、`/cpc univ` |
| `/cpc team <队伍名>` | `/cpc tm` |
| `/nk user <账号>` | `/nk card`、`/nk id`、`/nk identity`、`/nk info` |
| `/nk contest` † | `/nk contests` |
| `/nk standing <比赛ID> [用户标识]` | `/nk stand`、`/nk standings`、`/nk status` |
| `/nk standing-name <账号> <比赛名>` † | — |

### 日常工具与媒体

| 推荐入口 | 同样可用的完整路径和旧名 | 场景与权限 | 功能 |
| --- | --- | --- | --- |
| `/活着吗` † | `/fun.alive` | 公开 | 趣味问候 |
| `/选择 <选项一还是选项二>` † | `/fun.choose` | 公开 | 用“还是”、中文或英文逗号分隔至少两个选项，共不超过 500 字 |
| `/color [zh\|jp]` † | `/fun.color`、`/颜色`、`/色`、`/来个颜色`、`/来个色卡`、`/色卡` | 公开 | 随机查看中日传统色的色卡、色值与配色链接 |
| `/cook [菜名] [序号]` † | `/fun.cook`、`/来道菜`、`/做菜`、`/菜`、`/饿了`、`/我饿了` | 公开 | 随机选菜或按菜名查找，多个结果按序号选择 |
| `/dazs [问题]` † | `/fun.dazs`、`/答案之书` | 公开 | 从答案之书中随机抽取一句建议，仅供娱乐 |
| `/死了吗` † | `/fun.dead` | 公开 | 趣味问候 |
| `/hitokoto` | `/fun.hitokoto`、`/一言`、`/来句`、`/来一句`、`/来句话`、`/来一句话` | 公开 | 随机获取一言，附作者与出处 |
| `/qr <文本>` † | `/fun.qr`、`/qrcode`、`/二维码`、`/码` | 公开 | 把文本生成二维码，最多 1024 个 UTF-8 字节 |
| `/rand` † | `/fun.rand` | 公开 | 抽整数、排列、一言、色卡或竞赛题 |
| `/似了吗` † | `/fun.seems` | 公开 | 趣味问候 |
| `/shuffle <文本>` † | `/fun.shuffle`、`/打乱` | 公开 | 打乱一段不超过 500 字的文本，含空格时加引号 |
| `/hzys <文本>` † | `/media.speech`、`/hzls`、`/活字印刷`、`/活字乱刷` | QQ 好友私聊或群聊 | 使用本地授权语音片段朗读，最多 80 字 |
| `/trans <方向> <次数 1–999>` † | `/media.transform`、`/transform`、`/img_transform` | 公开 | 为后续回复设置镜像，i 恢复原图，l/r/t/b 对应左右上下 |

| 推荐动作 | 等价动作或快捷入口（保留原参数） |
| --- | --- |
| `/rand num <下界> <上界>` † | `/rand int` |
| `/rand color [zh\|jp]` † | — |
| `/rand seq <长度>` † | — |
| `/rand word` † | `/rand hitokoto`、`/rand sentence` |
| `/rand cf <标签或 all> [难度] [new]` † | — |
| `/rand atc <比赛类型> [难度]` † | — |

### 互动、游戏与音游

| 推荐入口 | 同样可用的完整路径和旧名 | 场景与权限 | 功能 |
| --- | --- | --- | --- |
| `/effect` † | `/fun.mc.effect` | 公开 | 随机获得效果、查看剩余时长或清除效果 |
| `/gamemode` † | `/fun.mc.gamemode` | 公开 | 切换自己的临时模式 |
| `/kill` † | `/fun.mc.kill` | 公开 | 随机返回营地并清除自身效果 |
| `/sleep [joking\|mc]` † | `/fun.mc.sleep` | 公开 | 说晚安，偶尔会在 30–120 秒后回复早上好 |
| `/1a2b [数字]` † | `/game.1a2b`、`/1a2b猜数字`、`/ab` | 公开 | 猜 4–6 位各不相同、首位非零的数字，A 表示位置正确，B 表示数字正确但位置不对 |
| `/tt [宽度]` † | `/game.garden`、`/方块花圃`、`/tetris`、`/tetris-project`、`/俄罗斯方块` | 公开 | 方块花圃，旋转后从指定列种植，凑满 2×2 花圃得分，撤销扣 5 分 |
| `/guess [数字]` † | `/game.interval`、`/猜数字`、`/区间猜数字`、`/interval` | 公开 | 在逐步缩小的闭区间猜数字，空参数开始或查看范围 |
| `/arcb50` † | `/game.rhythm.best50` | 公开 | 附 Yurisaki Best50 原图换算 B30，或计算单曲 Potential |
| `/arcapk` † | `/game.rhythm.version`、`/616sb`、`/guymygo` | 公开 | 查询管理员配置的版本号，不提供安装包 |

| 推荐动作 | 等价动作或快捷入口（保留原参数） |
| --- | --- |
| `/effect status` † | `/effect now` |
| `/effect clear` † | — |
| `/gamemode survival` † | `/gamemode 0`、`/gamemode 5`、`/gamemode d`、`/gamemode default`、`/gamemode s` |
| `/gamemode creative` † | `/gamemode 1`、`/gamemode c` |
| `/gamemode adventure` † | `/gamemode 2`、`/gamemode a` |
| `/gamemode spectator` † | `/gamemode 6` |
| `/1a2b stop` † | `/1a2b end`、`/1a2b finish`、`/1a2b 结束` |
| `/tt now` † | `/tt cur`、`/tt current`、`/tt map` |
| `/tt undo` † | `/tt back`、`/tt retract` |
| `/tt stop` † | `/tt end`、`/tt finish`、`/tt 结束` |
| `/guess stop` † | `/guess end`、`/guess finish`、`/guess 结束` |
| `/arcb50 score <定数> <分数> <TL\|NC\|HC\|EC\|FR\|PM>` † | — |

### 图库

| 推荐入口 | 同样可用的完整路径和旧名 | 场景与权限 | 功能 |
| --- | --- | --- | --- |
| `/添加来只 <类别>` | `/fun.pickone.add`、`/添加` | 公开 | 上传图片，需与指令同条发送，普通用户上传需审核 |
| `/审核来只` | `/fun.pickone.audit`、`/同意来只`、`/accept`、`/audit`、`/ac` | 超管 | 批量通过待审核图片，可先在网页检查 |
| `/capoo` | `/fun.pickone.capoo`、`/咖波` | 公开 | 随机获取咖波图片 |
| `/评论 <内容>` | `/fun.pickone.comment`、`/回复`、`/comment`、`/say`、`/reply` | 公开 | 评论本会话最后发出的图片 |
| `/评论来只 <类别> <图片ID前缀> <内容>` | `/fun.pickone.comment-id`、`/回复来只` | 公开 | 评论指定图片 |
| `/建图库 <英文标识> <名称>` | `/fun.pickone.create` | 本群群管 | 创建本群专属图库类别 |
| `/审核群图库` | `/fun.pickone.group-audit` | 本群群管 | 批量通过本群图库的待审核图片 |
| `/点赞` | `/fun.pickone.like`、`/喜欢`、`/爱`、`/love`、`/like` | 公开 | 点赞本会话一天内最后发出的图片 |
| `/点赞来只 <类别> <图片ID前缀>` | `/fun.pickone.like-id`、`/喜欢来只`、`/爱来只` | 公开 | 点赞指定图片 |
| `/预览来只 [类别] [图片ID前缀]` | `/fun.pickone.preview`、`/预览`、`/preview` | 公开 | 预览八张图片，指定图片 ID 前缀可获取原图 |
| `/随机来只` | `/fun.pickone.random`、`/随便来只` | 公开 | 从有图片的类别随机取图 |
| `/来只 [类别] [关键词 [编号]]` | `/fun.pickone.take`、`/pickone` | 公开 | 未指定关键词时随机取图。迁移版支持在关键词后给出候选编号 |

### 更新与重启

| 推荐入口 | 同样可用的完整路径和旧名 | 场景与权限 | 功能 |
| --- | --- | --- | --- |
| `/git` | — | 超管 | 查看代码与运行状态，更新或重启机器人 |
| `/git restart` | 迁移版另有 `/restart`、`/重启`、`/reboot`、`/去死` | 超管 | 通过守护进程重启当前版本，等同 /git restart |
| `/update` | — | 超管 | 更新稳定版、测试分支或恢复测试前备份 |

| 推荐动作 | 等价动作或快捷入口（保留原参数） |
| --- | --- |
| `/git status` | 迁移版另有 `/git commit` |
| `/git fetch` | 迁移版另有 `/git check`、`/git chk` |
| `/git log` | — |
| `/git pull` | `/update`<br>迁移版另有 `/git upd`、`/git update` |
| `/git restart` | — |
| `/git plog` | 迁移版另有 `/git last_log`、`/git pull_log` |
| `/update test <分支名>` | — |
| `/update restore` | — |
