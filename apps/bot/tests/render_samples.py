"""Deterministic offline OBot cards. Run this module in its own Python process."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from lxml import html

from framework.contests import Contest
from framework.views.contests import ContestBackend
from framework.views.gradients import ASSETS, gradients
from framework.views.help import HelpBackend
from framework.views.pickone import PickOneBackend
from framework.views.profile import ProfileBackend
from framework.views.takumi import CardRenderer


class SampleRenderer(CardRenderer):
    def gradient(self, *, dark=False):
        return gradients()[0 if dark else 186]


def help_model():
    groups = []
    examples = [
        (
            "通用",
            "快速开始",
            (("help", "[模块]", "查看可用指令", "帮助"), ("whoami", "", "查看当前身份", "我是谁")),
        ),
        (
            "竞赛",
            "赛程与榜单",
            (
                ("contest", "[日期]", "查看近日比赛", "比赛"),
                ("board", "<日期> [配置]", "查询历史榜单", "榜单"),
            ),
        ),
        (
            "训练",
            "账号资料",
            (
                ("cf", "<账号>", "查询 Codeforces 资料", "用户"),
                ("atc", "<账号>", "查询 AtCoder 资料", "段位"),
            ),
        ),
        (
            "图库",
            "分类与预览",
            (("take", "[类别]", "随机获取图片", "来只"), ("audit", "", "审核本群上传图片", "审核群图库")),
        ),
    ]
    for name, summary, entries in examples:
        commands = [
            dict(
                id=key,
                name=key,
                usage=f"/{key} {arg}".strip(),
                summary=text,
                mode="command",
                aliases=[alias],
                examples=[],
                permission="group_admin" if key == "audit" else "everyone",
            )
            for key, arg, text, alias in entries
        ]
        groups.append(dict(name=name, summary=summary, commands=commands))
    return dict(groups=groups)


def cases():
    yield "help", HelpBackend(), help_model(), ["指令帮助", "选填", "群管", "别名：/来只"]
    single = help_model()["groups"][2]
    single["commands"] = single["commands"][:1]
    single["commands"][0].update(
        usage="/cf contest\n/cf bind <账号>\n/cf rand [难度 [标签]]\n/cf duel <invite|accept|decline> [对手]\n/cf unbind\n/cf user [账号]",
        summary="查看比赛、绑定账号、选题与对战",
        examples=["/cf bind Example"],
    )
    yield (
        "help-single",
        HelpBackend(),
        dict(groups=[single], count=1),
        ["/cf contest", "/cf bind", "难度", "标签", "/cf duel", "/cf unbind", "/cf user"],
    )
    now = 1761497000
    contests = [
        asdict(
            Contest(
                f"example:{i}",
                source,
                platform,
                f"R{i + 1}",
                name,
                now + (i - 1) * 3600,
                7200,
                "公开练习赛",
                f"https://example.org/round/{i + 1}",
            )
        )
        for i, (source, platform, name) in enumerate(
            [
                ("cf", "Codeforces", "Codeforces Round 1 (Div. 2)"),
                ("atc", "AtCoder", "AtCoder Beginner Contest 2"),
                ("nk", "牛客", "高校新生程序设计竞赛"),
                ("atc", "AtCoder", "AtCoder Regular Contest 4"),
                ("cf", "Codeforces", "Educational Round 5"),
                ("nk", "牛客", "算法训练营 · 图论与网络流"),
                ("cf", "Codeforces", "Codeforces Round 7"),
                ("atc", "AtCoder", "AtCoder Beginner Contest 8"),
            ]
        )
    ]
    yield (
        "contests",
        ContestBackend(),
        dict(now=now, title="近日算法竞赛", items=contests),
        ["50% ET", "0% ET", "即将进行", "图论与网络流"],
    )
    yield (
        "detail",
        ContestBackend(),
        dict(now=now, title="比赛详情", items=contests[:1], detail=True),
        ["北京时间", "2025/10/26", "2025/10/27", "example:0"],
    )
    for identifier, platform, handle, rating, rank in (
        ("cf", "Codeforces", "Sample", 2140, "Master"),
        ("atc", "AtCoder", "Sample", 1700, "2 Kyu"),
        ("nk", "牛客", "程序设计训练队", 1550, "团队"),
        ("xcpc-student", "CPCFinder", "示例选手", 2034, "全站排名 #16"),
        ("xcpc-school", "CPCFinder", "示例高校", 2350, "高校战队"),
    ):
        xcpc = platform == "CPCFinder"
        title = "XCPC 获奖历史" if xcpc else "最近提交"
        model = dict(
            platform=platform,
            handle=handle,
            rating=rating,
            rank=rank,
            details=["示例大学"],
            avatar=(ASSETS / "Codeforces.png").read_bytes() if identifier == "cf" else None,
            metrics=[("金牌", "3"), ("银牌", "6"), ("铜牌", "2")]
            if xcpc
            else [("通过题数", "150"), ("本周过题", "7"), ("今日过题", "2")],
            sections=[
                {
                    "title": title,
                    "lines": ["区域赛 · 示例队 · 金牌"] if xcpc else ["A · Accepted", "B · Wrong Answer"],
                }
            ],
        )
        yield identifier, ProfileBackend(), model, [handle, str(rating), title]
    catalog = [
        dict(label=label, command_key=f"sample{i}", keys=[f"分类{i}"], image_count=i * 34)
        for i, label in enumerate(
            (
                "海鸥",
                "夏天",
                "小熊猫",
                "奶油",
                "雨天",
                "青蛙",
                "小海豹",
                "秋叶",
                "松鼠",
                "蓝天",
                "咖啡",
                "夜空",
            )
        )
    ]
    yield (
        "pickone",
        PickOneBackend(),
        dict(title="表情包图鉴", items=catalog),
        ["表情包图鉴", "小熊猫", "12 个类别"],
    )
    items = [
        dict(
            hash_id=f"a23bc{i:04d}",
            likes=i,
            comments=[],
            pickup_times=i * 2,
            thumbnail=(ASSETS / f"{name}.png").read_bytes() if name else None,
        )
        for i, name in enumerate(
            ("Contest", "AtCoder", "Help", None, "Codeforces", "Running", "Time", "Pick-One")
        )
    ]
    yield (
        "preview",
        PickOneBackend(),
        dict(title="预览", preview=True, categories=catalog, category_key="sample2", items=items),
        ["小熊猫", "a23bc0007", "缩略图暂不可用"],
    )


def render_all(directory):
    directory.mkdir(parents=True, exist_ok=True)
    renderer = SampleRenderer()
    report = {}
    for name, backend, model, expected in cases():
        with patch.object(renderer._engine, "prepare", wraps=renderer._engine.prepare) as prepare:
            (image,) = backend.pages(renderer, model)
        doc = html.fromstring(prepare.call_args.args[0])
        content = doc.xpath("//body")[0].text_content()
        assert all(word in content for word in expected), name
        assert len(doc.xpath("//footer/div[@class='credits']/p")) == 3
        (directory / f"{name}.png").write_bytes(image.data)
        report[name] = {"width": image.width, "height": image.height, "text": expected}
    (directory / "samples.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    render_all(parser.parse_args().directory)
