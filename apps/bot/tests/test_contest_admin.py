"""Exercise scheduled delivery, identity changes and the live review queue in isolation."""

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from sqlalchemy import update

from framework.clients.http import UpstreamError
from framework.contracts import AccessDenied, Role
from framework.messages import SendTarget
from framework.models import ContestPush, Identity, User
from framework.services.contests import ContestSnapshot

from .conftest import ROOT, USER
from .test_boards import context
from .test_contests import NOW, SAMPLE, stamp
from .test_curation import CONTEST, approve, ok
from .test_dashboard import login
from .test_dashboard import web as web

ADMIN = context(ROOT, Role.SUPERUSER, "room")
TARGET = SendTarget("QQ", "group", "room", bot_id="bot")
MANUAL = ("ICPC", "Demo", "Example Round", "261018130000", "18000", "示例大学")


@pytest_asyncio.fixture
async def admin(web, database):
    services, _ = web
    async with database() as session, session.begin():
        session.add_all([Identity(key=actor.identity_key, user_id=actor.id) for actor in (ROOT, USER)])
    manager = services.contest_admin
    manager.clock = lambda: NOW
    manager.reply.send_to = AsyncMock()
    await manager.enable(ADMIN, TARGET)
    return manager


def fake_snapshot(admin):
    admin.contests.collect = AsyncMock(return_value=ContestSnapshot((SAMPLE,), (), NOW))
    admin.contests.render_listing = AsyncMock(return_value=("first", "second"))


async def test_submission_duplicate_review_and_application(web):
    services, client = web
    manager = services.contest_admin
    _, headers = await login(services, client, ROOT)
    results = await asyncio.gather(*(manager.submit(ADMIN, *MANUAL) for _ in range(4)))
    assert sum("已提交" in result for result in results) == 1
    assert sum("在途提交" in result for result in results) == 3
    (submission,), count = await services.curation.run(lambda repo: repo.list_submissions())
    assert count == 1 and submission.author_id == ROOT.id and submission.status == "pending"
    assert submission.submitted_value["start_time"] == SAMPLE.start
    assert not (await services.contests.collect("manual")).items
    await approve(client, headers, submission.id)
    assert "在途提交" in await manager.submit(ADMIN, *MANUAL[:-1], "另一地点")
    assert not (await services.contests.collect("manual")).items
    ok(await client.post(CONTEST + "/admin/apply", headers=headers, json={}))
    (item,) = (await services.contests.collect("manual")).items
    assert item.name == MANUAL[2] and item.start == SAMPLE.start and item.supplement == MANUAL[-1]
    assert "已存在" in await manager.submit(ADMIN, *MANUAL)
    assert "已提交" in await manager.submit(ADMIN, *MANUAL[:3], "20261019130000", "3600")


async def test_dashboard_submission_is_never_overwritten_by_chat(web):
    services, client = web
    _, headers = await login(services, client, USER)
    entry = dict(
        platform=MANUAL[0],
        abbr="Dashboard",
        name=MANUAL[2],
        start_time=SAMPLE.start,
        duration=3600,
        supplement="Campus",
    )
    ok(await client.post(CONTEST + "/submissions", headers=headers, json={"contest": entry}), 201)
    assert "在途提交" in await services.contest_admin.submit(ADMIN, *MANUAL)
    (submission,), count = await services.curation.run(lambda repo: repo.list_submissions())
    assert count == 1 and submission.author_id == USER.id and submission.submitted_value == entry


async def test_invalid_manual_entries_do_not_reach_queue(web):
    services, _ = web
    for start, duration in (
        ("261018", "18000"),
        ("260229130000", "18000"),
        ("261018250000", "18000"),
        (MANUAL[3], "59"),
        (MANUAL[3], "604801"),
        (MANUAL[3], "60.1"),
        (MANUAL[3], "-1"),
    ):
        message = await services.contest_admin.submit(ADMIN, *MANUAL[:3], start, duration)
        assert "已提交" not in message and message
    assert await services.curation.run(lambda repo: repo.list_submissions()) == ([], 0)


async def test_authorization_and_cross_scene_rejection(admin):
    for role in (Role.EVERYONE, Role.GROUP_ADMIN):
        member = context(USER, role, "room")
        for method, args in (
            (admin.submit, MANUAL),
            (admin.enable, (TARGET,)),
            (admin.status, ()),
            (admin.disable, ()),
        ):
            with pytest.raises(AccessDenied):
                await method(member, *args)
    for target in (replace(TARGET, id="other"), replace(TARGET, bot_id="other")):
        with pytest.raises(AccessDenied):
            await admin.enable(ADMIN, target)


async def test_daily_claim_persists_over_parallel_run_and_reenable(admin):
    fake_snapshot(admin)
    results = await asyncio.gather(*(admin.daily() for _ in range(3)))
    assert results.count("complete") == 1
    assert [call.args for call in admin.reply.send_to.await_args_list] == [
        ("first", TARGET),
        ("second", TARGET),
    ]
    assert "平台已接受" in await admin.status(ADMIN)
    await admin.disable(ADMIN)
    await admin.enable(ADMIN, TARGET)
    assert await admin.daily() == "idle"
    admin.clock = lambda: NOW + 86400
    admin.contests.collect.return_value = ContestSnapshot(
        (replace(SAMPLE, start=SAMPLE.start + 86400),), (), NOW + 86400
    )
    assert await admin.daily() == "complete"
    assert admin.reply.send_to.await_count == 4


async def test_platform_failure_isolated_and_pages_reused(admin):
    fake_snapshot(admin)
    fallback = replace(TARGET, id="other")
    await admin.enable(context(ROOT, Role.SUPERUSER, "other"), fallback)

    async def send(message, target):
        if target == TARGET:
            raise ValueError("offline bot")

    admin.reply.send_to.side_effect = send
    assert await admin.daily() == "partial"
    assert [c.args[0] for c in admin.reply.send_to.await_args_list if c.args[1] == fallback] == [
        "first",
        "second",
    ]
    admin.contests.collect.assert_awaited_once()
    admin.contests.render_listing.assert_awaited_once()
    assert "投递失败" in await admin.status(ADMIN)
    assert await admin.daily() == "idle"


async def test_empty_partial_unavailable_and_manual_survival(admin):
    contests = admin.contests
    for client in contests.clients.values():
        client.contests = AsyncMock(side_effect=UpstreamError("private error"))
    assert await admin.daily() == "unavailable"
    listing = "".join(await contests.listing(ADMIN, today=True, image_available=False))
    assert "在线比赛来源均不可用" in listing and "private error" not in listing
    assert "均不可用" in "".join(await contests.detail(ADMIN, "Example", window="today", position=1))
    contests.clients["cf"].contests.side_effect = None
    contests.clients["cf"].contests.return_value = ()
    assert await admin.daily() == "partial"
    for key in ("atc", "nk"):
        contests.clients[key].contests = AsyncMock(return_value=())
    assert await admin.daily() == "empty"
    admin.reply.send_to.assert_not_awaited()
    manual = replace(SAMPLE, key="manual:1", source="manual")
    contests.collect = AsyncMock(
        return_value=ContestSnapshot((manual,), ("部分不可用",), NOW, ("atc", "cf", "nk"))
    )
    admin.reply.supports = Mock(return_value=False)
    assert await admin.daily() == "partial"
    assert "manual:1" in admin.reply.send_to.await_args.args[0]


async def test_native_grant_revocation_and_unlinked_identity(admin, database):
    fake_snapshot(admin)
    async with database() as session, session.begin():
        await session.execute(update(User).where(User.id == ROOT.id).values(superuser=False))
    assert await admin.daily() == "idle"
    assert "已暂停" in await admin.status(ADMIN)
    for grant in (ROOT.id, ROOT.identity_key):
        admin.identities.superusers = frozenset({grant})
        assert "已开启" in await admin.status(ADMIN)
    admin.identities.superusers = frozenset()
    assert await admin.daily() == "idle"
    await admin.enable(ADMIN, TARGET, "qq:root")
    admin.native_admins = lambda: {"qq:root"}
    assert "已开启" in await admin.status(ADMIN)
    admin.native_admins = lambda: set()
    assert await admin.daily() == "idle"
    admin.native_admins = lambda: {"qq:root"}
    await admin.identities.link(ROOT.identity_key, USER.id)
    assert await admin.daily() == "idle"
    admin.contests.collect.assert_not_awaited()


async def test_disabled_during_render_cannot_deliver_or_claim(admin):
    fake_snapshot(admin)

    async def render(*args, **kwargs):
        await admin.disable(ADMIN)
        return ("page",)

    admin.contests.render_listing.side_effect = render
    assert await admin.daily() == "idle"
    admin.reply.send_to.assert_not_awaited()
    await admin.enable(ADMIN, TARGET)
    fake_snapshot(admin)
    assert await admin.daily() == "complete"


@pytest.mark.parametrize("change", ["disable", "midnight"])
async def test_last_authority_check_cannot_send_an_obsolete_page(admin, database, change):
    fake_snapshot(admin)
    authorized = admin._authorized
    changed = False

    async def recheck(row):
        nonlocal changed
        async with database() as session:
            current = await session.get(ContestPush, row.scene)
        if current.last_status == "sending" and not changed:
            changed = True
            if change == "disable":
                await admin.disable(ADMIN)
            else:
                admin.clock = lambda: NOW + 86400
        return await authorized(row)

    admin._authorized = recheck
    await admin.daily()
    assert changed
    admin.reply.send_to.assert_not_awaited()


@pytest.mark.parametrize("reason", ["revoke", "midnight", "cancel"])
async def test_recheck_authority_and_day_before_next_page(admin, database, reason):
    fake_snapshot(admin)

    async def send(message, target):
        if reason == "revoke":
            async with database() as session, session.begin():
                await session.execute(update(User).where(User.id == ROOT.id).values(superuser=False))
        elif reason == "midnight":
            admin.clock = lambda: NOW + 86400
        else:
            raise asyncio.CancelledError

    admin.reply.send_to.side_effect = send
    if reason == "cancel":
        with pytest.raises(asyncio.CancelledError):
            await admin.daily()
        assert "结果未知" in await admin.status(ADMIN)
        assert await admin.daily() == "idle"
    else:
        await admin.daily()
        assert ("授权已失效" if reason == "revoke" else "日期已变化") in await admin.status(ADMIN)
    admin.reply.send_to.assert_awaited_once_with("first", TARGET)


async def test_today_filters_overlaps_before_selecting_same_name(admin):
    sample = replace(SAMPLE, key="cf:2", start=stamp("2026-10-17T23:59"))
    tomorrow = replace(SAMPLE, key="cf:3", start=SAMPLE.start + 86400)
    yesterday = replace(SAMPLE, key="cf:4", start=SAMPLE.start - 86400)
    contests = admin.contests
    contests.collect = AsyncMock(return_value=ContestSnapshot((tomorrow, yesterday, sample, SAMPLE), (), NOW))

    async def detail(query=SAMPLE.name, **kwargs):
        return "".join(await contests.detail(ADMIN, query, image_available=False, **kwargs))

    choices = await detail(window="today")
    assert "/今日比赛 cf:1" in choices and "/今日比赛 cf:2" in choices
    assert "cf:3" not in choices and "cf:4" not in choices
    assert "cf:2" in await detail(window="today", position=2)
    assert "序号" in await detail(window="today", position=3)
    assert "cf:3" in await detail("cf:3")
    assert "cf:3" not in await detail("cf:3", window="today")
    # An adjacent ID and a similar name cannot substitute for a contest outside this window.
    similar = replace(SAMPLE, name="cf:3", key="cf:30", abbr="CF3")
    contests.collect.return_value = ContestSnapshot((similar, tomorrow), (), NOW)
    assert "未找到" in await detail("cf:3", window="today")
    assert "cf:30" in await detail("CF:30", window="today")
