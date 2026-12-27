"""Superuser contest submissions and at-most-once daily scene delivery."""

import asyncio
import logging
from dataclasses import asdict
from datetime import datetime
from time import time
from uuid import uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.sqlite import insert

from ..catalog import CommandSpec
from ..contests import TIMEZONE, select_contests
from ..contracts import AccessDenied, Actor, Role
from ..curation.contestlist.imports import submit_manual
from ..curation.errors import StoreError, ValidationError
from ..messages import Image, SendTarget
from ..models import ContestPush, Identity, User
from .base import Service

logger = logging.getLogger(__name__)
MANAGE = CommandSpec("cp.contest_admin", "cp", "contest_admin", "比赛管理", permission=Role.SUPERUSER)
JOB = "contest.today"
STATUS = {
    "sending": "投递中或结果未知",
    "sent": "平台已接受",
    "failed": "投递失败或部分送达，请检查平台主动消息能力",
    "revoked": "授权已失效，请由超管重新开启",
    "expired": "日期已变化，已停止发送剩余页面",
}


async def require_admin(context):
    if not context.command_allowed or not await context.command_allowed(MANAGE):
        raise AccessDenied("Bot administrator required")


class ContestAdminService(Service):
    dependencies = ("contests", "identities", "clients.reply")

    @classmethod
    def build(cls, container):
        from nonebot import get_driver

        return cls(
            container.session_factory,
            container.contests,
            container.identities,
            container.clients.reply,
            lambda: get_driver().config.superusers,
        )

    def __init__(self, sessions, contests, identities, reply, native_admins, clock=time):
        self.sessions, self.contests, self.identities = sessions, contests, identities
        self.reply, self.native_admins, self.clock = reply, native_admins, clock
        self.scheduler = None

    async def start(self):
        from nonebot_plugin_apscheduler import scheduler

        self.scheduler = scheduler
        scheduler.add_job(
            self.daily,
            "cron",
            hour=9,
            minute=0,
            timezone=TIMEZONE,
            id=JOB,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )

    async def close(self):
        if self.scheduler and self.scheduler.get_job(JOB):
            self.scheduler.remove_job(JOB)

    async def submit(self, context, platform, abbr, name, start, duration, supplement=""):
        await require_admin(context)
        curation = self.contests.curation
        try:
            submission_id = await curation.run(
                submit_manual,
                curation.contestlist,
                context.actor,
                platform,
                abbr,
                name,
                start,
                duration,
                supplement,
            )
        except ValidationError as error:
            return str(error)
        except (OSError, StoreError):
            return "手动比赛列表暂时不可用，本次未提交。"
        return f"已提交比赛 #{submission_id}，待工作台审核并下发后才会显示。"

    async def enable(self, context, target: SendTarget, native_grant=None):
        await require_admin(context)
        if target.id != context.scene.external_id or target.bot_id != context.scene.app_id:
            raise AccessDenied("Target must be the current scene")
        values = dict(
            owner_id=context.actor.id,
            identity_key=context.actor.identity_key,
            native_grant=native_grant,
            target=asdict(target),
            revision=uuid4().hex,
        )
        async with self.sessions() as session, session.begin():
            await session.execute(
                insert(ContestPush)
                .values(scene=context.scene.key, **values)
                .on_conflict_do_update(index_elements=[ContestPush.scene], set_=values)
            )
        return "已开启本会话今日比赛推送。每天北京时间 09:00 发送，无比赛时跳过。"

    async def disable(self, context):
        await require_admin(context)
        async with self.sessions() as session, session.begin():
            await session.execute(
                update(ContestPush)
                .where(ContestPush.scene == context.scene.key)
                .values(target=None, native_grant=None, revision=uuid4().hex)
            )
        return "已关闭本会话今日比赛推送。"

    async def status(self, context):
        await require_admin(context)
        async with self.sessions() as session:
            row = await session.get(ContestPush, context.scene.key)
        if not row or not row.target:
            return "本会话今日比赛推送已关闭。"
        if not await self._authorized(row):
            return "本会话今日比赛推送已暂停，" + STATUS["revoked"] + "。"
        state = "正常" if self.scheduler and self.scheduler.get_job(JOB) else "未注册"
        result = f"本会话今日比赛推送已开启，每天北京时间 09:00，调度任务{state}。"
        if row.last_day:
            result += f"\n最近投递 {row.last_day} · {STATUS.get(row.last_status, '结果未知')}"
        return result

    async def _authorized(self, row):
        # Check the subscription revision, identity owner and stored role in one
        # database snapshot. Never carry an earlier revision over a role lookup.
        async with self.sessions() as session:
            stored = await session.scalar(
                select(User.superuser)
                .select_from(ContestPush)
                .join(Identity, Identity.key == ContestPush.identity_key)
                .join(User, User.id == Identity.user_id)
                .where(
                    ContestPush.scene == row.scene,
                    ContestPush.revision == row.revision,
                    ContestPush.target.is_not(None),
                    ContestPush.owner_id == User.id,
                    User.id == row.owner_id,
                    Identity.key == row.identity_key,
                )
            )
        if stored is None:
            return False
        return (
            stored
            or self.identities.configured_superuser(Actor(row.owner_id, row.identity_key))
            or bool(row.native_grant and row.native_grant in self.native_admins())
        )

    def _day(self):
        return datetime.fromtimestamp(self.clock(), TIMEZONE).date().isoformat()

    @staticmethod
    def _due(day):
        return or_(ContestPush.last_day.is_(None), ContestPush.last_day < day)

    async def _record(self, row, day, status):
        # Commit the attempt before contacting the platform. A lost acknowledgement
        # is ambiguous; replaying the entire list can duplicate already received pages.
        statement = update(ContestPush).where(
            ContestPush.scene == row.scene, ContestPush.revision == row.revision
        )
        if status == "sending":
            statement = statement.where(self._due(day))
        else:
            statement = statement.where(ContestPush.last_day == day)
        async with self.sessions() as session, session.begin():
            result = await session.execute(statement.values(last_day=day, last_status=status))
            return result.rowcount == 1

    async def _deliver(self, row, day, messages, target):
        if (
            not await self._authorized(row)
            or self._day() != day
            or not await self._record(row, day, "sending")
        ):
            return False
        try:
            async with asyncio.timeout(30):
                for message in messages:
                    if not await self._authorized(row):
                        await self._record(row, day, "revoked")
                        return False
                    if self._day() != day:
                        await self._record(row, day, "expired")
                        return False
                    await self.reply.send_to(message, target)
        except Exception:
            await self._record(row, day, "failed")
            raise
        await self._record(row, day, "sent")
        return True

    async def daily(self):
        now = self.clock()
        day = datetime.fromtimestamp(now, TIMEZONE).date().isoformat()
        async with self.sessions() as session:
            targets = (
                await session.scalars(
                    select(ContestPush).where(ContestPush.target.is_not(None), self._due(day))
                )
            ).all()
        # Every recipient sees the same public list. Render once per capability;
        # only bytes/text leave the rendering actor's artifact boundary.
        snapshot = None
        pages = {}
        sent = failed = skipped = 0
        for row in targets:
            try:
                if not await self._authorized(row):
                    continue
                target = SendTarget(**row.target)
                if snapshot is None:
                    snapshot = await self.contests.collect(now=now)
                    if not select_contests(snapshot.items, snapshot.now, today=True):
                        if snapshot.online_unavailable:
                            logger.warning("Contest push skipped: online sources unavailable")
                            return "unavailable"
                        return "partial" if snapshot.failed_sources else "empty"
                images = self.reply.supports(target.adapter, Image)
                if images not in pages:
                    pages[images] = await self.contests.render_listing(
                        Actor(row.owner_id, row.identity_key), snapshot, today=True, image_available=images
                    )
                if await self._deliver(row, day, pages[images], target):
                    sent += 1
                else:
                    skipped += 1
            except Exception as error:
                failed += 1
                logger.warning("Contest push failed: %s", type(error).__name__)
        if not sent:
            return "failed" if failed else "idle"
        return "partial" if failed or skipped or snapshot.failed_sources else "complete"
