import copy
import struct
from unittest.mock import Mock, patch

import pytest
from sqlalchemy import select

from framework.catalog import CommandCatalog, CommandDirectory, CommandSpec
from framework.clients.artifacts import ArtifactUnavailable
from framework.clients.jobs import QueueClosed, QueueFull
from framework.config import Settings
from framework.contracts import AccessDenied, Actor, RequestContext, Role, SceneKind, SceneRef
from framework.models import ImageArtifact
from framework.responses import text_chunks
from framework.runtime import Services
from framework.services.help import HelpService
from framework.views.help import CATEGORY_GAP, MAX_HEIGHT, HelpBackend
from framework.views.layout import fits
from framework.views.takumi import CardRenderer

from .conftest import ROOT, USER, access


def help_catalog():
    catalog = CommandCatalog()
    catalog.register_directory(CommandDirectory(("maintenance",), "维护与诊断"))
    catalog.register(
        CommandSpec(
            "help",
            "help",
            "help",
            "查看帮助",
            Role.EVERYONE,
            aliases=(),
            directory=(),
            examples=("/help render",),
        )
    )
    catalog.register(
        CommandSpec("status", "maintenance", "status", "运行状态", Role.SUPERUSER, aliases=("status",))
    )
    catalog.register(CommandSpec("nested", "tools", "nested.ping", "嵌套功能", Role.EVERYONE, hidden=True))
    catalog.register(
        CommandSpec(
            "private",
            "secret",
            "board",
            "私有榜单",
            Role.SUPERUSER,
        )
    )
    catalog.register(
        CommandSpec("dm", "dm", "identity", "私聊身份", Role.EVERYONE, scopes=frozenset({SceneKind.C2C}))
    )
    return catalog


def command_ids(model):
    return {command["id"] for group in model["groups"] for command in group["commands"]}


async def test_unmatched_suggestions_filter_permissions_scopes_and_hidden_commands():
    service = HelpService(help_catalog(), Mock())
    normal = await service.unmatched(access(), "/", "stats")
    assert "指令匹配失败 /stats，请检查指令语法后重试。" in normal
    assert "/status" not in normal and "运行状态" not in normal
    admin = await service.unmatched(access(Role.SUPERUSER), "!", "stats")
    assert "!status — 运行状态" in admin
    assert "私聊身份" not in await service.unmatched(access(), "/", "dm.identit")
    assert "私聊身份" in await service.unmatched(access(scene=SceneKind.C2C), "/", "dm.identit")
    assert "嵌套功能" not in await service.unmatched(access(), "/", "tools.nested.pin")
    empty = HelpService(CommandCatalog(), Mock())
    assert "你可能想用" not in await empty.unmatched(access(), "/", "unknown")


async def test_unmatched_suggestions_are_bounded_and_deduplicate_aliases():
    catalog = CommandCatalog()
    for index in range(5):
        catalog.register(
            CommandSpec(
                f"test.{index}",
                "test",
                f"ping{index}",
                f"测试{index}",
                aliases=(f"ping{index}", f"pang{index}"),
            )
        )
    response = await HelpService(catalog, Mock()).unmatched(access(), "/", "ping")
    suggestions = [line for line in response.splitlines() if " — " in line]
    assert len(suggestions) == 3
    assert len({line.split(" — ")[1] for line in suggestions}) == 3


async def test_full_help_filters_roles_and_scenes():
    catalog = help_catalog()
    model = await catalog.help_model(access())
    assert command_ids(model) == {"help", "nested"}
    assert model["count"] == 2
    text = catalog.help_model_text(model)
    assert "/help" in text and "/maintenance.status" not in text and "secret" not in text
    assert command_ids(await catalog.help_model(access(), "tools")) == {"nested"}
    assert command_ids(await catalog.help_model(access(scene=SceneKind.C2C))) == {"help", "nested", "dm"}
    assert not (await catalog.help_model(access(), "status"))["found"]
    assert command_ids(await catalog.help_model(access(Role.GROUP_ADMIN))) == {"help", "nested"}
    assert command_ids(await catalog.help_model(access(Role.SUPERUSER))) == {
        "help",
        "nested",
        "dm",
        "status",
        "private",
    }


async def test_superuser_full_help_is_identical_in_group_and_private():
    catalog = help_catalog()
    group = await catalog.help_model(access(Role.SUPERUSER))
    private = await catalog.help_model(access(Role.SUPERUSER))
    assert group == private and command_ids(group) == {"help", "nested", "status", "private", "dm"}


async def test_native_png_help_is_private_and_filtered(tmp_path, database):
    from PIL import Image as PILImage

    services = Services(
        Settings(obot_data_dir=tmp_path, obot_superusers=frozenset({ROOT.id})),
        help_catalog(),
        session_factory=database,
    )
    await services.start()
    context = RequestContext(
        USER, SceneRef("qq", "bot", SceneKind.GROUP, "g"), "event", command_allowed=access()
    )
    try:
        result = await services.help.reply(context, "")
        from framework.messages import Image, Message

        assert isinstance(result, tuple) and len(result) == 1 and isinstance(result[0], Message)
        data = next(part.source for part in result[0].parts if isinstance(part, Image))
        assert isinstance(data, bytes) and data.startswith(b"\x89PNG\r\n\x1a\n")
        async with database() as session:
            artifact = (await session.scalars(select(ImageArtifact))).one()
        assert fits(artifact.width, artifact.height) and artifact.height <= MAX_HEIGHT
        async with services.clients.artifacts.lease(USER, artifact.id) as path:
            with PILImage.open(path) as image:
                assert image.size == (artifact.width, artifact.height)
            assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        with pytest.raises(AccessDenied):
            async with services.clients.artifacts.lease(Actor("other", "other"), artifact.id, is_admin=False):
                pass
        is_root = await services.identities.is_superuser(ROOT)
        async with services.clients.artifacts.lease(ROOT, artifact.id, is_admin=is_root) as path:
            assert path.is_file()
        with pytest.raises(ArtifactUnavailable):
            async with services.clients.artifacts.lease(USER, "bad"):
                pass
    finally:
        await services.close()


@pytest.mark.parametrize("failure", [ImportError, TimeoutError, QueueFull, QueueClosed])
async def test_render_unavailable_returns_complete_permission_filtered_text(tmp_path, database, failure):
    services = Services(Settings(obot_data_dir=tmp_path), help_catalog(), session_factory=database)
    await services.start()
    try:
        context = RequestContext(
            USER, SceneRef("qq", "bot", SceneKind.GROUP, "g"), "event", command_allowed=access()
        )
        with patch.object(services.clients.renderer, "render_pages", side_effect=failure()):
            result = await services.help.reply(context, "")
        assert "/tools.nested.ping" in result and "/help" in result
        assert "私有榜单" not in result and "图片暂不可用" in result
        for query in ("render secret", "render status"):
            assert "没有找到" in await services.help.reply(context, query)
    finally:
        await services.close()


async def test_permission_change_during_render_does_not_send_stale_picture(tmp_path, database):
    services = Services(Settings(obot_data_dir=tmp_path), help_catalog(), session_factory=database)
    await services.start()
    current = Role.SUPERUSER

    async def check(spec):
        return await access(current)(spec)

    context = RequestContext(
        USER, SceneRef("qq", "bot", SceneKind.GROUP, "g"), "event", command_allowed=check
    )
    try:

        async def changed(*args, **kwargs):
            nonlocal current
            current = Role.EVERYONE
            return ()

        with patch.object(services.clients.renderer, "render_pages", side_effect=changed):
            result = await services.help.reply(context, "")
        assert isinstance(result, str) and "运行状态" not in result
        assert "权限发生变化" in result and "/tools.nested.ping" in result
    finally:
        await services.close()


async def test_many_commands_paginate_without_omission_or_clipping():
    catalog = CommandCatalog()
    for index in range(34):
        catalog.register(
            CommandSpec(
                f"many.c{index:02}",
                "many",
                f"c{index:02}",
                "较长的中文说明用于检查折行：" + "可用功能 " * 9,
                Role.EVERYONE,
                examples=(f"/many.c{index:02} 参数",),
            )
        )
    model = await catalog.help_model(access())
    backend = HelpBackend()
    renderer = CardRenderer()
    _, pages = backend.layout(renderer, model)
    assert pages and all(1 <= len(page) <= 4 for page in pages)
    assert flatten_ids(pages) == [spec.id for spec in catalog.commands]
    images = list(backend.pages(renderer, model))
    assert len(images) == len(pages)
    for image in images:
        assert struct.unpack(">II", image.data[16:24]) == (image.width, image.height)
        assert image.width == 4496 and image.height <= MAX_HEIGHT and fits(image.width, image.height)
    oversized = copy.deepcopy(model)
    oversized["groups"][0]["commands"][0]["summary"] = "长说明" * 5000
    with pytest.raises(ValueError, match="exceeds"):
        backend.layout(renderer, oversized)


def flatten_ids(pages):
    return [key for page in pages for column in page for group in column for key, _ in group.commands]


def layout_model(counts):
    return {
        "title": "分栏测试",
        "count": sum(counts),
        "groups": [
            {
                "name": f"module{index}",
                "summary": "模块说明",
                "commands": [
                    {
                        "id": f"m{index}.c{number}",
                        "name": f"module{index}.command{number}",
                        "mode": "command",
                        "summary": "功能说明",
                        "usage": f"/module{index}.command{number}",
                        "aliases": [],
                        "examples": [f"/module{index}.command{number} 参数"],
                    }
                    for number in range(count)
                ],
            }
            for index, count in enumerate(counts)
        ],
    }


@pytest.mark.parametrize("counts", [(4,), (2, 1), (2, 1, 1), (1,) * 7, (0, 1, 0)])
def test_help_uses_narrow_canvas_only_for_one_command_and_keeps_all_categories(counts):
    model = layout_model(counts)
    renderer = CardRenderer()
    options, pages = HelpBackend().layout(renderer, model)
    assert options["width"] == (1172 if sum(counts) == 1 else 4496)
    assert flatten_ids(pages) == [command["id"] for group in model["groups"] for command in group["commands"]]
    assert not HelpBackend().layout(renderer, layout_model((0, 0)))[1]


def test_whole_categories_keep_original_order_and_geometry():
    model = layout_model((1, 4, 2, 1, 3, 1))
    renderer = CardRenderer()
    _, pages = HelpBackend().layout(renderer, model)
    assert len(pages) == 1 and len(pages[0]) <= 4
    assert [c.title for column in pages[0] for c in column] == [f"module{i} · 模块说明" for i in range(6)]
    image = next(HelpBackend().pages(renderer, model))
    assert image.width == 4496 and fits(image.width, image.height)


def test_overflow_preserves_every_command_in_order_and_repeats_category_heading():
    model = layout_model((140, 3, 2, 1))
    model["groups"][0]["summary"] = "多行模块标题 " * 20
    renderer = CardRenderer()
    _, pages = HelpBackend().layout(renderer, model)
    assert len(pages) > 1
    assert flatten_ids(pages) == [c["id"] for group in model["groups"] for c in group["commands"]]
    assert sum(c.title.startswith("module0 ") for page in pages for column in page for c in column) > 1
    assert all(fits(img.width, img.height) for img in HelpBackend().pages(renderer, model))


def test_long_single_module_uses_columns_before_pages():
    _, pages = HelpBackend().layout(CardRenderer(), layout_model((20,)))
    assert len(pages) == 1 and len(flatten_ids(pages)) == 20


def test_long_text_help_splits_losslessly():
    text = ("中文帮助。\n" * 600) + "a" * 3200
    chunks = text_chunks(text)
    assert len(chunks) > 1 and "".join(chunks) == text
    assert all(len(chunk) <= 1500 for chunk in chunks)
    assert not text_chunks("")
    with pytest.raises(ValueError):
        text_chunks("x", 0)


async def test_explicit_text_help_never_invokes_renderer(tmp_path, database):
    services = Services(Settings(obot_data_dir=tmp_path), help_catalog(), session_factory=database)
    await services.start()
    try:
        context = RequestContext(
            USER, SceneRef("qq", "bot", SceneKind.GROUP, "g"), "event", command_allowed=access()
        )
        with patch.object(
            services.clients.renderer, "render_pages", side_effect=AssertionError("text should not render")
        ):
            result = await services.help.reply(context, draw=False)
        assert isinstance(result, str) and "/help" in result and "/maintenance.status" not in result
    finally:
        await services.close()


def test_long_catalog_uses_space_before_large_categories_and_balances_the_whole_reply():
    # A short first section followed by a category larger than one column used to
    # leave most of the first column blank and force a nearly empty second page.
    model = layout_model((2, 17, 10, 4, 9, 3, 2, 2, 1, 2))
    renderer = CardRenderer()
    _, pages = HelpBackend().layout(renderer, model)
    assert len(pages) == 1 and len(pages[0]) == 4
    assert len(pages[0][0]) == 2
    assert pages[0][0][-1].title == pages[0][1][0].title
    assert flatten_ids(pages) == [c["id"] for group in model["groups"] for c in group["commands"]]
    heights = [sum(g.height for g in col) + CATEGORY_GAP * (len(col) - 1) for col in pages[0]]
    assert min(heights) > max(heights) * 0.8
    (image,) = HelpBackend().pages(renderer, model)
    assert fits(image.width, image.height)
