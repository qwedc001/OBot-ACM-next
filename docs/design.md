# OBot 视觉设计

网页采用 [OBot-EP](https://github.com/Floating-Ocean/OBot-EP/tree/3e417697c31934008fd32ac7ca06f923b31ffd98) 的 Vue / Element Plus 架构，并保留 OBotLogo、主题状态与基础样式。原机器人参考 [OBot-ACM](https://github.com/Floating-Ocean/OBot-ACM) 的 Pixie 帮助与随机选择渲染，特别是 `src/render/pixie/render_pick_one.py` 的分类色和卡片层次。榜单继续由固定版本的 Peeper 绘制，不在网页复制绘图逻辑。

## 原有审美

原 OBot 的图形首先强调信息层次：重字标题、宽松留白、圆角画布。资料卡和 Peeper 用一张柔和的渐变承载正文，指标以字号与位置区分；帮助图按模块分栏，分组线、指令、说明逐级减弱。随机选择的类别色用于识别分类，不把每个字段装进彩色小卡片。

EP 的参考重点是工具入口、插件导航、主题变量和直接的操作流程。工作台保留灰白底、细边线与蓝绿品牌色，去掉页面光斑、重复英文小标题、口号和悬浮抬升。导航用选中下划线；功能入口写清实际用途。品牌标志保留原设计，不因扫描器误报重画。

## 网页约定

| 层次 | 约定 |
| --- | --- |
| 背景 | 浅色沿用 `#eceef4` / `#f6f7fb`，正文近黑 `#171a26`；暗色使用现有深蓝主题变量 |
| 品牌 | 蓝 `#5d90b2` 到绿 `#4e7f70`，用于标志与主要标题 |
| 卡片 | 8 / 12 / 16 px 圆角层级，实色表面与细边线，避免重复底框与彩色阴影 |
| 工具色 | 训练榜单绿色、指令目录紫色、运行状态蓝色；同一工具跨导航与卡片保持一致 |
| 文本 | 标题明确、正文简短、说明弱化；指令和参数使用等宽字体 |
| 交互 | 主操作清晰，次操作克制；加载、失败、空记录均有明确状态 |

首页使用工具卡片和简短说明，工具内部使用共同导航、页标题和内容容器。移动端改为单栏，表单两列收为一列，导航可横向滚动；页面本身不应横向溢出。390 px 手机与 1440 px 桌面纳入浏览器验收，支持系统主题、手动切换和减少动画偏好。

指令页用模块筛选与关键词搜索，搜索覆盖用法和示例；示例按钮直接复制，空结果可以清除筛选。模块内按行排列指令，别名用普通文字，避免一组字段套多层卡片。绑定页先显示必填内容，可选显示设置折叠。榜单生成后聚焦并滚动到带配置名、日期的预览，支持放大和下载；切换范围或刷新后不展示旧请求的图片。

帮助文案统一从 CommandSpec 供给文字、图片和网页：说明以“查看／查询／生成／上传”等动作开头，不加句末句号；用法只写指令语法，必填参数用 `<参数>`、可选参数用 `[参数]`、选项用 `a|b`，不把操作提示塞进参数。示例使用具体值，优先通过 `example_alias` 显示已注册的短别名；验证码等必须动态获取的值不编造示例。附图、引用消息、审核等要求写在说明中。文字帮助使用“指令 — 说明”后列出用法、别名、示例；图片以用法为标题，随后展示说明、别名、示例。子指令列表统一为“指令语法 — 动作说明”，并保留原有权限过滤。图片按每行用法分别排版，必填参数标实线，可选参数标虚线。

## 图片配色

自绘图用 Takumi 加载 Na1co Sans。比赛列表和详情从本地 uiGradients 目录随机选取二色线性渐变或三色径向渐变，色序可反转。帮助图筛选末端亮度不超过 0.75 的配色，叠加深色遮罩 `#090909ee`。同一任务的测量、绘制和分页共用所选渐变，页脚标明实际编号和名称。资料卡按段位选色。PickOne 按全部类别的拼音顺序分配彩虹色，跨页和预览保持一致。

| 使用位置 | 颜色依据 | 色值 |
| --- | --- | --- |
| Codeforces | 当前 Rating，分界 1200/1400/1600/1900/2100/2300/2400 | `#808080` / `#008000` / `#03A89E` / `#0000FF` / `#AA00AA` / `#FF8C00` / `#BBBB00` / `#FF0000` |
| AtCoder | 最高 Kyu/Dan/King 段位，与原版一致 | 灰、棕、绿、青、蓝、黄、橙、红；Kyu 每两级一色，1–2 Dan 黄、3–4 Dan 橙、5 Dan 及以上红 |
| 牛客 | 当前 Rating，分界 700/1100/1500/2000/2400/2800 | `#B4B4B4` / `#C177E7` / `#5EA1F4` / `#25BB9B` / `#FFD700` / `#FF8800` / `#FF020A` |
| CPCFinder 选手与学校 | 当前 Rating，分界 400/800/1200/1600/2000/2400 | 灰、绿、青、蓝、黄、橙、红 |

资料卡为 1472 px 单栏，从 `#FCFCFC` 渐变到提亮 30% 的段位色，叠加白色遮罩（152/255）。头像区、Rating 色带、统一字号指标格与详情分节依次排列。头像为 176 px 圆角方形，缺失时收拢身份区。Client 异步取回数据，视图不联网。

## 版式与资源

图标来自 [Floating-Ocean/OBot-ACM](https://github.com/Floating-Ocean/OBot-ACM/tree/530f1518e9764a7c3ae194c5c0ccddec76e6d393/lib/Render-Images)，ICPC 和 CCPC 图标来自[同一资源目录](https://github.com/Floating-Ocean/OBot-ACM/tree/5b7358f/lib/Render-Images)，沿用 AGPL-3.0。原项目的字号、分栏与配色规则由 OBot 的视图和模板复现。新旧引擎的字形、字距和换行有差异，回归以可读性、信息完整和实际测量尺寸为准。

- 帮助使用已鉴权的指令目录和明确的权限标记。完整目录按原版四栏保留模块顺序。仅有一条指令时使用 1172 px 单栏卡。整组放不下一页时按完整指令续栏，重复标题并均衡各页栏高。枚举优先在竖线后换行。
- 比赛列表使用查询快照的时间，按北京时间显示。各状态组独立编号，最长组有 1–5、6–12、13 条以上时分别使用一、二、三栏。ET 是已用时间比例，从 0% 增至 100%。分页时分别在栏数不变的区间内计算最多可展示的条目。详情卡独立呈现跨日时间、补充说明和查询标识。
- 帮助和比赛正文栏宽 916 px，栏间距 192 px。按实际折行高度分配连续区块。通用外框 32 px，左右留白 96 px，顶部 136 px，底部 152 px。
- PickOne 图鉴固定四列，显示分类计数和数量条。预览最多八张，缩略图保留透明通道，缺图时显示占位文字。单图超限按整行分页，无法出图时回退文字。原始媒体直发。

## 合成样图

| 模板 | 公开示例 |
| --- | --- |
| 帮助 | [权限、别名和参数](rendering/help.png) · [单条多行用法](rendering/help-single.png) |
| 比赛 | [阶段与分栏](rendering/contests.png) · [跨日详情](rendering/detail.png) |
| 公开资料 | [Codeforces](rendering/cf.png) · [AtCoder](rendering/atc.png) · [牛客](rendering/nk.png) |
| XCPC | [选手](rendering/xcpc-student.png) · [学校](rendering/xcpc-school.png) |
| PickOne | [分类图鉴](rendering/pickone.png) · [透明图与缺图](rendering/preview.png) |

在仓库根目录运行 `uv run --locked --extra render python apps/bot/tests/render_samples.py .codex/gallery` 可离线重绘。样图使用合成数据和固定渐变。[回归记录](rendering/samples.json) 列出尺寸与关键文字。`test_view_samples.py` 检查渲染前的文档内容、页脚行数和 PNG 实际尺寸，字体与换行的视觉质量另行看图复核。

## 统一图片信息区

OBot 自行渲染的图片（如帮助图、资料卡）使用 `apps/bot/framework/views/footer.py` 的 `CardFooter`，正文后保留间距和一条细分隔线，固定三行：

1. `OBot's Next ACM Bot · v版本号`：版本来自 `framework.__version__`，不在各渲染器手工填写。
2. `https://github.com/qwedc001/OBot-ACM-next`：公共项目地址，不读取部署 endpoint。
3. `© OBot-Next-Dev-Team · 配色`：段位色使用十六进制值，目录渐变使用编号和名称；多页帮助附页码。

主行 26 px，次行 22 px，行间距 10 px，分隔线后留 28 px；按实际内容宽度测量、必要时换行。浅色和深色画布只切换文字／分隔线透明度，结构保持一致。信息区不放用户标识、内部地址或凭据。

资料卡和帮助图在自己的画布中预留信息区高度，分页图每页都要包含。第三方工具生成的图片（如 Peeper Board）保留原有布局和署名，不追加 OBot 信息区。第三方 PNG 在发送限制内原字节交付，仅在超出尺寸限制时等比例缩小，不裁切、不加边框或水印。

设计复核使用 [kill-ai-slop](https://github.com/yetone/kill-ai-slop/tree/main/skill) 的扫描、人工判定与截图流程。扫描不是禁用渐变的规则：图片渐变由产品明确选用，原品牌标志、代码等宽字体、链接下划线和真实状态点均有用途，保留。

状态必须来自实际接口：没有机器人连接时显示“尚未连接”，没有处理记录时显示空状态，不填充演示统计。用户界面只展示当前可操作内容；权限检查、凭据与会话细节留在开发文档。绑定页不回显已有密码，提交后清空输入。

新增工具沿用主题变量、工具清单和共享外壳，只增加自己的视图与业务内容。EP 来源说明保留在样式和组件文件中，后续调整优先修改公共变量，避免每个工具维护另一套视觉系统。

## Takumi 自绘接口

Python 3.12，`takumi-py==0.5.0`。先执行 `git submodule update --init --recursive`，再执行 `uv sync --locked --extra render`。这里使用 [Na1co Sans 6598bdd](https://github.com/Floating-Ocean/na1co-sans/tree/6598bdde1e4db1ea4c310cc224832193f035abd0) 替代旧引擎依赖自带的 OPPOSans。字体按 SIL OFL 1.1 分发，由 `apps/bot/framework/views/assets/na1co-sans` 独立锁定。两种 wheel 均随附 Medium、Bold、Black 三个原始 TTF 和 OFL.txt，绘图不依赖系统字体或 Peeper 的目录。渐变目录来自 Easy-Pixie 0.0.10 随附的 uiGradients，396 项保持原顺序，许可见 `views/assets/GRADIENTS-LICENSE.txt`。

分层参考 Peeper 的模板与展示模型。HTML、CSS 置于 `framework/views/templates/<功能>/`，共用画布、页脚宏和基础样式在 `templates/shared/`。视图映射展示字段、选择版式与分页。`CardRenderer` 组合包内模板、颜色和页脚，确保所有变量自动转义，缺字段时拒绝渲染。`framework/rendering/engine.py` 仅处理字体注册、资源转换、测量和 PNG 输出。

在 `framework/views/` 定义可导入的无状态类。注册和调用仍走 `renderer.register`、`render` / `render_pages`，由调用者按原顺序发送并处理图片不可用时的文字回复。

```python
from framework.views.takumi import TakumiBackend, view


class NoticeBackend(TakumiBackend):
    def pages(self, renderer, model):
        def body(rows):
            return view("shared/text.html", rows=rows)

        yield from renderer.paginate(model["rows"], body, title=model["title"])
```

单页可直接 `yield renderer.card(body, title=..., stylesheet="notice/card.css")`。模板和 CSS 由开发者固定，文本通过自动转义的模板变量传入。动态颜色限已校验色值。头像和缩略图用 `renderer.image(data, max_side=512)` 预处理，支持 PNG、JPEG、GIF、WebP，输入限 8 MiB 和 4194304 像素，保留透明通道。视图不请求网络。传入纯文本时直接转义，只有 `view` 的返回值作为嵌套模板使用。

每个任务在独立解释器里创建一个引擎。使用现有 JobQueue 的并发、超时和取消回收，不再排第二次队。测量和绘制共用编译后的文档，页脚参与测量；单页超过 8192 边长或 2400 万像素时按完整条目分页，单条放不下则回退文字。单张 PNG 另受产物字节上限约束。第三方图片沿用独立输出路径。

用 `uv run --locked --extra render pytest -q apps/bot/tests/test_takumi.py apps/bot/tests/test_render_processes.py` 在临时数据库里生成合成中文图片并检查授权、分页、尺寸、队列、超时、取消和失败恢复。

发布包验证使用 `uv build --wheel --out-dir dist` 和 `uv build --wheel --package obot-acm-nonebot --out-dir dist`，再执行 `python apps/bot/tests/check_render_wheels.py dist/obot_acm_*.whl`，逐字节检查模板、字体和许可。
