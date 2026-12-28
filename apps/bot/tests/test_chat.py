"""Deterministic, offline interaction tests. No platform credentials or network."""

import asyncio
import importlib.util
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from random import Random
from unittest.mock import AsyncMock, Mock

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from framework.clients.reply import DeliveryFailed
from framework.contracts import RequestContext, SceneKind, SceneRef
from framework.messages import Message, SendTarget
from framework.services.chat import ChatService, interaction_key
from framework.services.mc import MCService

from .conftest import ROOT, USER

A = RequestContext(USER, SceneRef("qq", "app", SceneKind.GROUP, "A"), "request")
B = replace(A, scene=replace(A.scene, external_id="B"))
TARGET = SendTarget("QQ", "group", "A", bot_id="app", reply_id="request", reply_sequence=2)


def test_chain_threshold_normalization_window_exclusions_and_distinct_authors():
    now = [0]
    service = ChatService(clock=lambda: now[0], excluded={B.scene.key})
    for author in ("a", "b", "c"):
        assert not service.repeat(B.scene, author, "茶")
        assert not service.repeat(replace(A.scene, kind=SceneKind.C2C), author, "茶")
    for _ in range(3):
        assert not service.repeat(A.scene, "a", "茶 水")
    assert service.repeat(A.scene, "b", " 茶   水 ")
    for author in ("a", "b", "c"):
        assert not service.repeat(A.scene, author, "重复")
    now[0] = 61
    assert not service.repeat(A.scene, "c", "重复")
    assert not service.repeat(A.scene, "a", "其他")
    assert not service.repeat(A.scene, "b", "重复")
    assert not service.repeat(A.scene, "c", "重复")
    assert service.repeat(A.scene, "b", "重复")


def test_mimic_only_recent_delivered_group_text_no_raw_content_retained():
    now = [10]
    service = ChatService(clock=lambda: now[0])
    service.remember(A.scene, Message("只在群里说过"))
    assert not service.repeat(B.scene, "a", "只在群里说过")
    assert service.repeat(A.scene, "b", "只在群里说过")
    assert not service.repeat(A.scene, "c", "只在群里说过")
    now[0] += 60
    assert service.repeat(A.scene, "a", "只在群里说过")
    assert "只在群里说过" not in repr(service._rooms)
    now[0] += 241
    assert not service.repeat(A.scene, "b", "只在群里说过")
    service.remember(A.scene, Message("嗯"))
    assert not service.repeat(A.scene, "a", "嗯")
    for i in range(20):
        service.remember(A.scene, Message(f"回复 {i}"))
    assert not service.repeat(A.scene, "a", "回复 0")
    assert service.repeat(A.scene, "a", "回复 19")


async def test_addressed_keywords_and_cooldown():
    now = [0]
    service = ChatService(clock=lambda: now[0])
    assert service.allow_addressed(interaction_key(A))
    assert not service.allow_addressed(interaction_key(replace(A, actor=ROOT)))
    assert service.allow_addressed(interaction_key(B))
    now[0] += 10
    assert service.allow_addressed(interaction_key(A))
    assert await service.keyword("你是谁啊") == "我是 O 宝。"
    assert await service.keyword("") and await service.keyword("x" * 255)
    if importlib.util.find_spec("pypinyin"):
        assert await service.keyword("mao") == "喵"


def test_modes_effects_and_actor_scene_boundaries():
    now = [1]
    rng = Mock()
    rng.choice.side_effect = lambda options: options[0]
    rng.randint.return_value = 90
    mc = MCService(AsyncMock(), rng=rng, clock=lambda: now[0])
    assert "已添加" in mc.effect(A)
    assert "已延长" in mc.effect(A)
    assert "03:00" in mc.effect_status(A)
    for _ in range(400):
        mc.effect(A)
    assert "495:00" in mc.effect_status(A)
    assert "没有" in mc.effect_status(replace(A, actor=ROOT))
    assert "没有" in mc.effect_status(B)
    assert "已清除 1" in mc.mode(A, "旁观者")
    assert "已在" in mc.mode(A, "旁观者")
    for result in (mc.effect(A), mc.reset(A), mc.clear(A), mc.sleep(A, TARGET).text):
        assert "不能" in result
    now[0] += 91
    assert "没有" in mc.effect_status(A)
    mc.effect(A)
    assert "已清除 1" in mc.reset(A)
    rng.choice.side_effect = lambda options: options[-1]
    assert "瞬间" in mc.effect(A)
    assert "没有" in mc.effect_status(A)


async def test_single_date_job_routes_original_reply_and_cleans_up():
    now = [10]
    scheduler = AsyncIOScheduler()
    scheduler.start(paused=True)
    rng = Random(0)
    rng.random = lambda: 0
    reply = AsyncMock()
    mc = MCService(reply, scheduler=scheduler, rng=rng, clock=lambda: now[0])
    try:
        result = mc.sleep(A, TARGET)
        assert result.job_id and "晚安" in result.text
        job = scheduler.get_job(result.job_id)
        assert len(scheduler.get_jobs()) == 1
        assert 30 <= job.args[-1] - now[0] <= 120
        assert not mc.sleep(replace(A, actor=ROOT), TARGET).job_id
        assert not mc.sleep(B, None).job_id
        now[0] = job.args[-1]
        await job.func(*job.args)
        await job.func(*job.args)
        reply.send_to.assert_awaited_once_with("[MC-Sleep] 早上好。", TARGET)
        stale = scheduler.get_job(mc.sleep(A, TARGET).job_id)
        now[0] = stale.args[-1] + 11
        await stale.func(*stale.args)
        assert reply.send_to.await_count == 1 and not mc.sleeping
        reply.send_to.side_effect = DeliveryFailed()
        failed = scheduler.get_job(mc.sleep(A, TARGET).job_id)
        await failed.func(*failed.args)
        assert not mc.sleeping
        pending = mc.sleep(A, TARGET)
        await mc.close()
        assert not mc.sleeping and not scheduler.get_job(pending.job_id)
    finally:
        scheduler.shutdown(wait=False)
        await asyncio.sleep(0)


def test_native_chat_routing():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "tests.chat_probe"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0 and "chat ok" in result.stdout, result.stdout + result.stderr
