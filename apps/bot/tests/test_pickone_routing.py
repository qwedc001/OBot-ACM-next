"""Synthetic public/group libraries and scene-local references."""

import asyncio
import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.contracts import Role
from framework.curation.pickone import chat
from framework.curation.pickone.hashing import base62_to_md5
from framework.models import PickOneContext
from framework.services.scene_access import scene_scope

from .conftest import access
from .test_boards import context
from .test_curation import seed_pickone
from .test_dashboard import web as web
from .test_pickone_groups import manager, png

URLS = ["https://images.example.com/sample.png"]


async def test_writes_require_unique_literal_target_before_download(web):
    services, _ = web
    public, name, _ = await seed_pickone(services)
    pick = services.pickone
    admin = await manager(services, "room")
    await pick.create_category(admin, "local", "Cats", ["猫", "本群"])
    await pick.create_category(admin, "rand", "随机")
    local = services.curation.group_pickone(scene_scope(admin.scene))
    services.clients.http.download = AsyncMock(return_value=png("green"))
    for keyword in (None, "", "RAnd", "随机", "随便", "cats", "猫", "locl", "group:cats", "other:local"):
        with pytest.raises(chat.StoreError):
            await pick.upload(admin, keyword, URLS)
    with pytest.raises(chat.StoreError):
        await pick.upload(context(), "group:local", URLS)
    services.clients.http.download.assert_not_awaited()
    assert not public.audit_count() and not local.audit_count()
    assert public.list_images("cats") == [name]
    assert "group:rand" in {item["command_key"] for item in await pick.in_scene(admin, chat.categories)}
    with pytest.raises(chat.StoreError, match="/添加 group:rand"):
        await pick.select(admin, "group:rand")
    result = await pick.upload(admin, "GROUP:rand", URLS)
    assert result["added"] == 1 and len(local.list_images("rand")) == 1
    assert not public.audit_count()
    member = replace(admin, command_allowed=access(Role.EVERYONE))
    assert (await pick.upload(member, "本群", URLS))["pending"] == 1
    assert local.audit_count() == 1 and not public.audit_count()
    assert (await pick.upload(admin, "public:cats", URLS))["pending"] == 1
    assert public.audit_count() == 1


async def test_explicit_likes_and_comments_do_not_use_random_or_ambiguous_categories(web):
    services, _ = web
    public, name, _ = await seed_pickone(services)
    pick = services.pickone
    admin = await manager(services, "room")
    await pick.create_category(admin, "local", "cats")
    stat = public.get_image_stat("cats", name)
    for keyword in ("rand", "cats", "cat"):
        with pytest.raises(chat.StoreError):
            await pick.like(admin, keyword, stat.hash_id)
        with pytest.raises(chat.StoreError):
            await pick.comment(admin, "example", keyword, stat.hash_id)
    with pytest.raises(chat.StoreError):
        await pick.like(admin, "public:cats")
    assert public.get_image_stat("cats", name).likes == stat.likes
    assert not public.get_image_stat("cats", name).comments


async def test_recheck_category_and_role_after_attachment_download(web):
    services, _ = web
    public, _, _ = await seed_pickone(services)
    pick = services.pickone
    admin = await manager(services, "room")
    local = services.curation.group_pickone(scene_scope(admin.scene))

    async def change(*args, **kwargs):
        await pick.create_category(admin, "local", "cats")
        return png("red")

    services.clients.http.download = AsyncMock(side_effect=change)
    result = await pick.upload(admin, "cats", URLS)
    assert result["failed"] == 1 and not public.audit_count() and not local.audit_count()
    allowed = True

    async def check(spec):
        return allowed and spec.permission == Role.GROUP_ADMIN

    async def demote(*args, **kwargs):
        nonlocal allowed
        allowed = False
        return png("blue")

    services.clients.http.download.side_effect = demote
    result = await pick.upload(replace(admin, command_allowed=check), "group:local", URLS)
    assert result["pending"] == 1 and not local.list_images("local")
    assert not public.audit_count() and local.audit_count() == 1


def test_numbered_matches_are_bounded_and_deterministic():
    stats = [SimpleNamespace(name=str(i), ocr_text="示例图片", comments=[]) for i in reversed(range(7))]
    assert chat.search(stats, ("示例",))[0].name == "0"
    assert chat.search(stats, ("示例", "2"))[0].name == "1"
    assert chat.search(stats, "示例 5")[0].name == "4"
    for index in ("0", "-1", "6", "999", "9" * 5000):
        with pytest.raises(chat.StoreError, match="编号"):
            chat.search(stats, ("示例", index))
    with pytest.raises(chat.StoreError, match="超出范围"):
        chat.search(stats[:1], "示例 2")
    with pytest.raises(chat.StoreError, match="没有找到"):
        chat.search(stats, "missing 1")
    stats[-1].comments.append("周末 2")
    assert chat.search(stats, ("周末 2",))[0].name == "0"


async def test_previews_survive_switches_and_concurrent_updates_per_scene_and_category(web):
    services, _ = web
    public, _, _ = await seed_pickone(services)
    pick = services.pickone
    admin = await manager(services, "room")
    await pick.create_category(admin, "cats", "local")
    local = services.curation.group_pickone(scene_scope(admin.scene))
    for store in (public, local):
        for label in ("zz1", "zz2"):
            path = store.category_dir("cats") / (base62_to_md5(label) + ".gif")
            path.write_bytes(png("green"))
    cats = {cat.img_key: cat for cat in pick.libraries(admin).list_categories()}
    await asyncio.gather(
        pick.remember_preview(admin, cats["public:cats"], [{"hash_id": "zz1"}]),
        pick.remember_preview(admin, cats["group:cats"], [{"hash_id": "zz2"}]),
    )
    for category, expected in (("public:cats", "zz1"), ("group:cats", "zz2")):
        assert (await pick.select(admin, category, prefix="zz"))[1].hash_id == expected
        assert (await pick.target(admin, category, "zz"))[1] == base62_to_md5(expected) + ".gif"
    with pytest.raises(chat.StoreError, match="多张"):
        await pick.select(context(group="other"), "public:cats", prefix="zz")
    async with services.session_factory() as session, session.begin():
        row = await session.get(PickOneContext, admin.scene.key)
        row.preview = {"category": "public:cats", "ids": ["zz2"], "at": time.time()}
    assert (await pick.select(admin, "public:cats", prefix="zz"))[1].hash_id == "zz2"
    await pick.remember_preview(admin, cats["group:cats"], [{"hash_id": "zz1"}])
    async with services.session_factory() as session, session.begin():
        row = await session.get(PickOneContext, admin.scene.key)
        assert set(row.preview) == set(cats)
        row.preview = {**row.preview, "public:cats": {"ids": ["zz2"], "at": time.time() - 86401}}
    with pytest.raises(chat.StoreError, match="多张"):
        await pick.select(admin, "public:cats", prefix="zz")
    assert (await pick.select(admin, "group:cats", prefix="zz"))[1].hash_id == "zz1"
