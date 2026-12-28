# 从 OBot-ACM 切换到 Next 的离线演练

对应 [#24](https://github.com/qwedc001/OBot-ACM-next/issues/24)。旧版依据 [5b7358f](https://github.com/Floating-Ocean/OBot-ACM/tree/5b7358f3dbcd97dc22b51905086d585b20d16986)。只在离线副本上运行。工具不启动 Bot，不访问平台，不导入旧密码，不启用推送。

## 先确定归属

1. 留存旧程序版本、时区、任务清单、只读数据快照，以及 Next 原有的数据库、密钥和数据目录的同批备份。在隔离环境完成 Next 自身的 ORM 升级。停止写入后用 SQLite 备份接口取得一致副本，不要单独复制正在使用的主数据库文件。
2. 逐个确认旧用户与 Next 的 `bot_identities.key` 对应。按完整平台、机器人、身份类型和开放 ID 核对。群成员 ID 和私聊 ID 不能靠昵称合并。工具只查询已有身份，不创建人、角色和权限。
3. 先按[榜单说明](boards.md)在各会话重新绑定，群配置由原申请人在原群确认。对照旧 `obot_apply_to`、`obot_push_to`、私有范围和站点逐项登记。每个已授权会话独立配置，多个目标允许共享同一源快照。核对域路径、名次过滤、时区、当日归属和历史公开范围。保持推送关闭。
4. 在仓库之外的私有目录准备 `plan.json`，从已确认的 Next 配置读取 `id,scope,host,revision`，不导出凭据。示例仅展示结构。

```json
{
  "users": {"legacy-A": "qq:bot:c2c_user:example"},
  "boards": {
    "school_1": [
      {"id":"config-a","scope":"actor:person","host":"https://oj.example.org/d/team/","revision":"rev-a"},
      {"id":"config-b","scope":"scene:qq:bot:group:room","host":"https://oj.example.org/d/team/","revision":"rev-b"}
    ]
  }
}
```

无法确认的旧行、疑似同人、重复账号、重复比赛、未归属媒体和越权目标分别留在隔离清单，记录原位置、原因与处理人。只调整演练副本，校对原数等于纳入数加隔离数。不要为通过校验伪造映射或补写积分。

## 准备 lib 副本

| 路径 | 处理与核对 |
| --- | --- |
| `Duel/codeforces.json` | 按旧 ID 键入。仅状态 2 转入已绑定账号，0 和 1 只保留 PTT，待绑定须重走验证。旧历史是每场结算后的绝对分，最后一条应等于当前分。旧版 [settle_duel](https://github.com/Floating-Ocean/OBot-ACM/blob/5b7358f3dbcd97dc22b51905086d585b20d16986/src/data/data_duel_cf.py) 可能漏存第一位选手的更新，单方缺口无法从分数恢复。已完结详情及进行中对局不从分数反推。切换前结清或取消在途对局。 |
| `Peeper-Board-Generator/data/<obot_conf_id>_<id>-YYYY-MM-DD.json` | 仅放日期文件，保留原修改时间。新快照按配置、日期、修订号核对。平铺姓名和旧版缺失注册时间、题号兼容读取。只保留排名与提交所需字段，依当前配置重算打星。缺日留空。 |
| `Contest-List-Renderer/manual_contests.json` | 原数组按平台、开始时间和名称检查冲突。保留补充、未知字段和顺序。 |
| `Pick-One` | 完整复制 config.json、分类目录、图片、parser.json 与 `__AUDIT__` 并保留时间。兼容纯文字描述。核对待审、描述、点赞、评论与抽取次数。未描述图片单列，描述无图或无法识别的图停止演练。旧公开库只进公开区，群图库使用独立目录。 |

[旧版图库](https://github.com/Floating-Ocean/OBot-ACM/blob/5b7358f3dbcd97dc22b51905086d585b20d16986/src/data/data_pick_one.py#L203-L216)把附件原样保存为 `.gif`，内容也可能是 PNG、JPEG 等。保留文件名和原始字节，避免破坏图片 ID、描述和去重。演练对正式图片和待审图片应用相同的聊天发送上限及缩略图解码检查，超过 10 MiB 或无法解码时先隔离核查。

使用普通文件副本。确认为空的数据集用空对象（用户、图库配置）、空数组（比赛）或空映射（榜单）明确表示。没有完成盘点时不能用空文件代替缺失来源。用同一版应用的读取器验收文件，工具不会改写这两份文件库。

工具用当前项目的迁移脚本在内存中创建空库，逐一检查基线副本的迁移版本、业务表和列。映射全部为空时也检查。遇到旧版本时，另取副本按升级流程迁移。不要手动改版本号。工具本身不升级基线。

快照文件必须平铺，重演时修订号、内容及原采集时间均须相同。若更正了时间戳，请从原基线重新演练。空题号继续按标题区分题目。提交时间在任何常用时区都无法对应文件日期时，汇总中会出现 `out_of_day_submissions`。先核对时区和日期，不自动改写或丢弃提交。

比赛和图库先检查原始 JSON，重复键、空白文件和未登记的描述文件均须处理。通过后仍由应用的读取器核对业务内容。

## 执行、复核与回滚

在项目根目录执行。以环境变量 STAGE 指向离线私有目录，其中有 lib、plan.json 和 base.sqlite3。输出仅含汇总或冲突位置。映射和数据库不得进入日志、工单或 Git。

```sh
uv sync --locked --extra render
uv run --locked python -m framework.legacy --lib "$STAGE/lib" --database "$STAGE/base.sqlite3" --mapping "$STAGE/plan.json"
uv run --locked python -m framework.legacy --lib "$STAGE/lib" --database "$STAGE/base.sqlite3" --mapping "$STAGE/plan.json" --output "$STAGE/candidate.sqlite3"
uv run --locked python -m framework.legacy --lib "$STAGE/lib" --database "$STAGE/candidate.sqlite3" --mapping "$STAGE/plan.json"
```

- 默认仅在临时库中演练。指定输出时，所有校验和外键检查通过才发布候选文件，已有路径拒绝覆盖。要求目标文件系统支持硬链接。候选库和原密钥同等敏感。
- 核对 players、bindings、pending_skipped、history、source_days、snapshots 及两种文件库的数量。快照目标总数为每个源日期乘该配置已确认目标数再求和。第三次运行应有 reused_players 等于 players，reused_snapshots 等于 snapshots。没有命中的计数可省略，按零处理。
- 将校验过的比赛文件和图库分别放入**空的候选**数据目录下 `curation/Contest-List-Renderer/` 和 `curation/Pick-One/`。已有内容先逐条解决冲突，不覆盖 Next 原目录或 `Pick-One-Groups`。用真实读取器再核对文件、数量、权限和待审状态。
- 演练失败时丢弃候选副本，重开基线库核实原记录数和字节不变。正式切换前冻结旧写入和定时任务，再对最终增量重做校验。旧日结 00:00，Next 默认 00:05 采集昨日、00:30 推送。逐项核对当日是否已发，包括今日比赛，避免两个调度器同时工作。
- 新实例先保持业务只读或隔离流量，校验登录、私有与群范围、抽样快照和图库，再逐项开放写入与明确授权的推送。出现错绑、越权、重复投递或对账不符立即停新任务、封存新增记录。核对增量后恢复同批程序、数据库、文件与密钥，确认只有旧实例接收流量，再按已发清单恢复任务。

## 验收范围

- `uv run --locked --extra render pytest -q apps/bot/tests/test_legacy.py apps/bot/tests/test_cf_duel.py apps/bot/tests/test_boards.py apps/bot/tests/test_pickone_groups.py apps/bot/tests/test_group_dashboard.py` 使用合成数据，覆盖新旧格式、重放、重复结算、跨群隔离、候选回滚和授权边界。
- 联合 [#15](https://github.com/qwedc001/OBot-ACM-next/pull/15) 和 [#31](https://github.com/qwedc001/OBot-ACM-next/pull/31) 验证 test_qq_attachments.py、test_qq_patches.py 和 test_whoisthis.py。无下载地址的附件不能拖垮事件。投稿只取本条消息可用图片。私有引用图另行检查可见性。未点名机器人、仅点名他人保持静默，仅点名机器人提示目标，点名双方时再按权限执行。
- 真实平台仍需单独获准核对 QQ 身份、附件与引用图、主动消息额度、群管撤权、Hydro 凭据、时区和榜单送达。公开图库只由超管审核，群管仅处理本群。演练不代替真实推送、生产恢复与切换签收。

## 联合版本切换前的抽查

在包含[迁移子任务](https://github.com/qwedc001/OBot-ACM-next/issues/16)和[绘图改造](https://github.com/qwedc001/OBot-ACM-next/issues/17)的候选版本中，用隔离账户和模拟发送端核对下表。按实际合入范围记录结果，未部署的能力单独标记。抽查以[旧版模块注册表](https://github.com/Floating-Ocean/OBot-ACM/blob/5b7358f3dbcd97dc22b51905086d585b20d16986/src/module/__init__.py)和[根入口](https://github.com/Floating-Ocean/OBot-ACM/blob/5b7358f3dbcd97dc22b51905086d585b20d16986/robot.py)为准。

| 场景 | 抽查方法和预期差异 |
| --- | --- |
| 帮助、身份与运维 | 用普通成员、群管、超管分别比对 `/help`、`/help text` 与实际执行权限。确认 `/whoami` 可公开使用，`/ping` 与重启限超管。旧配置重载改用 `/git restart`，实例标识、暂停与恢复由服务器管理。 |
| 竞赛、榜单与比赛 | 同名用户在两个群分别查询，确认不串用配置。复查今日筛选、跨日时间、聊天导入待审、09:00 比赛推送与撤权。分别核对比赛与榜单的推送目标和开关。 |
| 随机、图像与语音 | 用 `/rand num 7 7` 验证边界。开启镜像后扫描色卡与含连续空格的二维码，确认内容保持原样。断开可选菜谱与语音资源，检查缺失提示。 |
| 互动和识别 | 同时在两群开始和结束游戏，验证互不影响。旧 `/tt` 进入方块花圃，收获条件改为填满 2×2。复读依赖普通群消息。引用来源不明确时应要求重新附图。音游版本只读管理员配置的来源。 |
| 渲染与降级 | 递归初始化子模块，核对中文、分页、长参数、二维码、信息区和第三方原图。再以不装渲染组件的环境启动，检查文字回退。Peeper 仍走固定版本的 CLI。 |
