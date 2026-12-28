# 日常工具

使用 `/help fun` 查看目录，使用 `/help rand` 查看抽取语法。下列短名都是 `fun` 下的公开别名，群聊中需要点名机器人。

| 输入示例 | 行为 |
| --- | --- |
| `/选择茶还是咖啡`、`/选择 春，夏,秋，冬` | 返回从 1 开始的选项序号。允许紧接“选择”输入，支持“还是”及中英文逗号，至少两个选项，禁止空项 |
| `/打乱 "hello world"`、`/shuffle 春夏秋冬` | 重排字符，保留重复字符。含空格的文本要加引号 |
| `/rand num -5 8`、`/rand int 8 -5` | 在闭区间内等概率取整数，端点允许相等或倒序，绝对值不超过 10 亿 |
| `/rand seq 12` | 将 1 到指定长度的整数打乱，每个数恰好出现一次。长度为 1 至 500，长序列分条发送 |
| `/rand word`、`/rand hitokoto`、`/rand sentence` | 与 `/一言` 共用缓存和错误提示 |
| `/rand cf dp 1400-1600 new`、`/rand cf all new` | 必填标签或 `all`，可追加难度或区间，最后的 `new` 排除第 1000 场之前的题。含空格的标签加引号 |
| `/rand atc abc 800-1200`、`/rand atc all` | 先写比赛类型，再选填难度或区间。支持负难度，例如 `-800--500`。类型筛选与 AtCoder 选题共用 |
| `/答案之书 今天适合刷题吗`、`/dazs 要继续吗` | 在本地抽一句建议。空问题沿用 `[答案之书] <empty>` |
| `/活着吗`、`/似了吗`、`/死了吗` | 分别回复“你猜捏”“？”“？？？”。维护指令 `/ping` 仍仅超级管理员可用 |

选择、打乱和问题文本分别限 500 个字符。随机选择、打乱、抽整数和排列改用本地伪随机数，仅供娱乐，省去旧版对 random.org 的请求。每条 `/rand` 只执行一种操作。抽题直接使用现有 Codeforces 服务和 AtCoder 客户端。

## 答案资源

沿用旧版固定的 [OBot-Dazs 提交](https://github.com/Floating-Ocean/OBot-Dazs/tree/0ffe524c0408c3a888a1c5e01078f4553802ede5)。上游 README 标明主要整理自 [answerbook](https://github.com/zhang-brook/answerbook)。在仓库根目录初始化资源即可使用。

```sh
git submodule update --init -- third-party/obot-dazs
```

服务按需在线程中读取该目录下的 `dazs_ans.json`。它应是 UTF-8 编码的非空字符串数组，每条 1 至 500 字，文件上限 256 KiB。资源缺失和内容损坏会分别提示，其他工具仍可使用。补齐文件后下一次查询即可生效。

更新时在子模块检出已审核的提交，检查来源、许可与上述格式，在主仓库提交新的子模块指针。部署端运行同一条初始化命令同步固定版本，机器人不会追踪上游分支。

## 色卡、二维码和菜谱

| 输入 | 行为 |
| --- | --- |
| `/color`、`/色卡 zh`、`/rand color jp` | 默认从中国传统色抽取，也支持日本传统色。显示 HEX、RGB 和 HSV。小二维码链接到对应的 gradients.app 色值页，生成过程不访问外站。 |
| `/qr 你好 世界`、`/二维码 https://example.org` | 保留正文内部的空白、引号和换行。上限 1024 个 UTF-8 字节，生成时不访问二维码内容。群内请勿编码私密信息。 |
| `/cook`、`/来道菜`、`/做菜 鸡蛋 2` | 留空随机选择。先按完整菜名查找，再按不区分大小写的子串匹配。同名保留分类并按稳定顺序编号。一次显示前 12 个结果，可缩小关键词范围。 |

版式放在 `framework/views/templates/tools`。二维码由 qrcode 生成矩阵，用 Takumi 画矢量路径，保留四模块静区。图形依赖在 `render` extra 内，扫码回归使用仅开发环境安装的 zxing-cpp。图片服务忙、不可用或平台不支持图片时，颜色和菜谱返回文字，二维码只提示失败，不复述内容。

### 资源

递归初始化子模块并执行 `uv sync --locked --extra render`。固定的 [OBot-Color-Rand](https://github.com/Floating-Ocean/OBot-Color-Rand/tree/b6badf6eba6ff4a5ca04074556b341162c3d6d6d) 提供两份 JSON，共 526 种中国色和 250 种日本色。服务运行时只读取本地文件。

菜谱沿用旧版的 [HowToCook 快照](https://github.com/Anduin2017/HowToCook/tree/58c1b9af7900a9489c340bca39ef94a9a62314b1)。该版本包含 375 份 Markdown 菜谱。只需菜谱正文和许可证，图片、外链与内嵌标签都不会触发下载。把 DATA_DIR 指向 Next 实际数据目录，在资源路径为空时安装。

```sh
dest="$DATA_DIR/resources/HowToCook"
git clone --filter=blob:none --no-checkout https://github.com/Anduin2017/HowToCook.git "$dest"
git -C "$dest" sparse-checkout set --no-cone '/dishes/**/*.md' '/LICENSE*'
git -C "$dest" checkout --detach 58c1b9af7900a9489c340bca39ef94a9a62314b1
```

自备菜谱放在同一 `dishes` 树下。索引最多 2000 个文件，单篇最多 32 KiB、6000 字符、240 个有效行。超长菜谱按测量结果分页，每次最多 6 张图，超过时降级为分页文字。缺失资源仅影响相关命令，安装后直接重试。
