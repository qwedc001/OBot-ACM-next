"""Codeforces 1v1 duel service and PTT rating settlement."""

import logging
import random
import secrets
import time
from collections.abc import Callable

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..clients.codeforces import CodeforcesClient
from ..contracts import RequestContext, SceneKind
from ..models import CFBinding, CFDuel, CFUserPtt
from .base import Service

logger = logging.getLogger(__name__)

# Pairing code expiry: 5 minutes
PAIRING_EXPIRE_SECONDS = 5 * 60


class PttSystem:
    """PTT (Potential Rating) settlement system based on Elo mechanism."""

    MIN_PTT = -500
    MAX_PTT = 6000
    BASE_RATING = 1400
    BASE_K = 128

    # Extra bonuses for the first 6 duels (sums to 1400)
    BONUSES = [500, 350, 250, 150, 100, 50]

    @classmethod
    def get_calc_ptt(cls, user_ptt: int, contest_count: int) -> int:
        calc_ptt = user_ptt + 1400
        for count, bonus in enumerate(cls.BONUSES):
            if contest_count == count:
                break
            calc_ptt -= bonus
        return calc_ptt

    @classmethod
    def calculate_ptt_change(cls, r_a: int, r_b: int, outcome: int, difficulty: int) -> tuple[int, int]:
        """
        Calculate PTT rating changes.
        :param r_a: User A calculated PTT
        :param r_b: User B calculated PTT
        :param outcome: 0=A win, 1=B win, 2=Tie
        :param difficulty: Problem difficulty rating (800~3000)
        :return: (delta_a, delta_b)
        """
        difficulty = max(800, min(difficulty, 3000))
        difficulty_factor = difficulty / 3000.0
        inc_k = 2.0 * (difficulty_factor**0.9)
        dec_k = difficulty_factor**1.6

        ptt_factor_a = (r_a - cls.MIN_PTT) / (cls.MAX_PTT - cls.MIN_PTT)
        ptt_factor_b = (r_b - cls.MIN_PTT) / (cls.MAX_PTT - cls.MIN_PTT)

        exp_a = 1.0 / (1.0 + 10.0 ** ((r_b - r_a) / 400.0))
        exp_b = 1.0 - exp_a

        if outcome == 0:  # A win
            delta_a = cls.BASE_K * inc_k * (1.0 - exp_a) * (1.0 - ptt_factor_a)
            delta_b = cls.BASE_K * dec_k * (0.0 - exp_b) * ptt_factor_b
        elif outcome == 1:  # B win
            delta_a = cls.BASE_K * dec_k * (0.0 - exp_a) * ptt_factor_a
            delta_b = cls.BASE_K * inc_k * (1.0 - exp_b) * (1.0 - ptt_factor_b)
        else:  # Tie
            delta_a = cls.BASE_K * 0.08 * max(0.0, difficulty_factor - ptt_factor_a)
            delta_b = cls.BASE_K * 0.08 * max(0.0, difficulty_factor - ptt_factor_b)

        return int(round(delta_a)), int(round(delta_b))

    @classmethod
    def apply_delta(cls, current_ptt: int, history: list[int], raw_delta: int) -> tuple[int, int]:
        """
        Applies rating delta with cold-start bonuses and boundary checks.
        Returns: (new_ptt, final_delta)
        """
        contest_count = len(history)
        calc_ptt = cls.get_calc_ptt(current_ptt, contest_count)
        new_calc_ptt = max(cls.MIN_PTT, min(calc_ptt + raw_delta, cls.MAX_PTT))

        if contest_count < len(cls.BONUSES):
            delta = raw_delta + cls.BONUSES[contest_count]
        else:
            delta = new_calc_ptt - calc_ptt

        new_ptt = current_ptt + delta
        return new_ptt, delta


class CFDuelService(Service):
    dependencies = ("clients.codeforces",)

    @classmethod
    def build(cls, container):
        return cls(container.session_factory, container.clients.codeforces)

    def __init__(self, session_factory: Callable[[], AsyncSession], cf_client: CodeforcesClient):
        self.session_factory = session_factory
        self.cf_client = cf_client

    async def get_bound_handle(self, user_id: str) -> str | None:
        async with self.session_factory() as session:
            binding = await session.get(CFBinding, user_id)
            if binding and binding.status == "bound":
                return binding.handle
            return None

    async def get_user_ptt(self, user_id: str) -> tuple[int, list[int]]:
        async with self.session_factory() as session:
            user_ptt = await session.get(CFUserPtt, user_id)
            if user_ptt:
                return user_ptt.ptt, list(user_ptt.contest_history or [])
            return 0, []

    @staticmethod
    async def _still_bound(session: AsyncSession, user_id: str, handle: str) -> bool:
        binding = await session.get(CFBinding, user_id)
        return bool(binding and binding.status == "bound" and binding.handle == handle)

    async def get_active_duel_for_user(self, session: AsyncSession, user_id: str) -> CFDuel | None:
        # Start the short SQLite write transaction before reading occupancy. Two
        # simultaneous challenges or accepts must not both see an available player.
        await session.execute(
            update(CFDuel)
            .where(
                CFDuel.sender_id == user_id, CFDuel.status == "pending", CFDuel.expires_at <= time.time()
            )
            .values(status="expired")
        )
        return await session.scalar(
            select(CFDuel)
            .where(
                or_(CFDuel.sender_id == user_id, CFDuel.receiver_id == user_id),
                CFDuel.status.in_(["pending", "active"]),
            )
            .order_by(CFDuel.created_at.desc())
            .limit(1)
        )

    @staticmethod
    def _busy_message(duel: CFDuel, scene: str) -> str:
        if duel.scene != scene:
            return "你在其他群或频道已有对战，请先回到原处处理。"
        if duel.status == "pending":
            return f"你已有等待接受的对战请求（对战码：{duel.pair_code}），请勿重复发起。"
        return f"你当前正在对战中（对战码：{duel.pair_code}），无法加入新对战。"

    async def challenge(
        self,
        context: RequestContext,
        rating_range: str | None = None,
        tag: str | None = None,
    ) -> tuple[bool, str]:
        """
        Initiate a 1v1 duel challenge.
        """
        user_id = context.actor.id
        if context.scene.kind not in {SceneKind.GROUP, SceneKind.CHANNEL}:
            return False, "请在同一个群或频道内发起和接受对战。"
        scene_key = context.scene.key

        # 1. Check if user is bound
        handle = await self.get_bound_handle(user_id)
        if not handle:
            return False, "你当前未绑定 Codeforces 账号，请先使用 /cf bind [handle] 进行绑定。"

        # Validate rating range if provided
        if rating_range:
            rating_range = rating_range.strip()
            try:
                if "-" in rating_range:
                    parts = rating_range.split("-")
                    if len(parts) != 2:
                        return False, "难度范围格式错误，应为单个数字或范围（例如 1400 或 1200-1500）。"
                    r_low, r_high = int(parts[0]), int(parts[1])
                else:
                    r_low = r_high = int(rating_range)
            except ValueError:
                return False, "难度范围必须为有效数字（例如 1400 或 1200-1500）。"

            if r_low < 800 or r_high > 3500:
                return False, "难度范围超出限制，单题难度需在 800-3500 之间。"
            if r_low > r_high:
                return False, f"难度范围下限（{r_low}）不能大于上限（{r_high}）。"

        now = time.time()
        async with self.session_factory() as session, session.begin():
            # 2. Check if user already in an active or pending duel
            existing = await self.get_active_duel_for_user(session, user_id)
            if existing:
                return False, self._busy_message(existing, scene_key)
            if not await self._still_bound(session, user_id, handle):
                return False, "绑定已变更，请重新发起对战。"

            for _ in range(8):
                pair_code = secrets.token_hex(3).upper()
                if not await session.scalar(select(CFDuel.id).where(CFDuel.pair_code == pair_code)):
                    break
            else:
                return False, "暂时无法分配对战码，请稍后重试。"

            duel = CFDuel(
                scene=scene_key,
                pair_code=pair_code,
                sender_id=user_id,
                sender_handle=handle,
                status="pending",
                rating_range=rating_range,
                tag=tag,
                created_at=now,
                expires_at=now + PAIRING_EXPIRE_SECONDS,
            )
            session.add(duel)

        msg = (
            f"已发起 Codeforces 1v1 对战请求！\n"
            f"发起者：{handle}\n"
            f"对战码：{pair_code}\n\n"
            f"请对手在 5 分钟内发送 /cf duel accept {pair_code} 接受对战。"
        )
        return True, msg

    async def accept(self, context: RequestContext, pair_code: str) -> tuple[bool, str]:
        """
        Accept an existing challenge, select problem and start the duel.
        """
        user_id = context.actor.id
        if context.scene.kind not in {SceneKind.GROUP, SceneKind.CHANNEL}:
            return False, "请在同一个群或频道内发起和接受对战。"
        scene_key = context.scene.key
        pair_code = pair_code.strip().upper()

        handle = await self.get_bound_handle(user_id)
        if not handle:
            return False, "你当前未绑定 Codeforces 账号，请先使用 /cf bind [handle] 进行绑定。"

        # Step 1: Validate in a short transaction before making API calls.
        async with self.session_factory() as session, session.begin():
            existing = await self.get_active_duel_for_user(session, user_id)
            stmt = select(CFDuel).where(CFDuel.pair_code == pair_code)
            duel = (await session.scalars(stmt)).first()
            if not duel:
                return False, "对战码无效或不存在，请检查输入。"

            if duel.scene != scene_key:
                return False, "无法跨群或跨场景接受对战，请在发起对战的对应场景中接受。"

            if duel.sender_id == user_id:
                return False, "你不能接受自己发起的对战。"

            if duel.status != "pending" or duel.expires_at <= time.time():
                if duel.status == "pending":
                    duel.status = "expired"
                return False, "该对战请求已失效或已被接受。"

            if existing:
                return False, self._busy_message(existing, scene_key)
            if not await self._still_bound(session, user_id, handle):
                return False, "绑定已变更，请重新接受对战。"
            if not await self._still_bound(session, duel.sender_id, duel.sender_handle):
                duel.status = "canceled"
                return False, "发起者绑定已变更，请重新发起对战。"
            if duel.sender_handle.lower() == handle.lower():
                return False, "双方必须绑定不同的账号。"

            sender_id = duel.sender_id
            duel_id = duel.id
            duel_tag = duel.tag
            duel_rating_range = duel.rating_range
            sender_handle = duel.sender_handle
            receiver_handle = handle

        # Step 2: Codeforces API calls (outside of database transaction)
        # 1. Fetch ratings
        r_a = await self.cf_client.get_user_rating(sender_handle)
        r_b = await self.cf_client.get_user_rating(receiver_handle)
        r_avg = ((r_a or 1400) + (r_b or 1400)) // 2

        # Parse rating range
        min_r, max_r = max(800, r_avg - 250), min(3000, r_avg + 250)
        if duel_rating_range:
            try:
                if "-" in duel_rating_range:
                    parts = duel_rating_range.split("-")
                    min_r, max_r = int(parts[0]), int(parts[1])
                else:
                    val = int(duel_rating_range)
                    min_r, max_r = val, val
            except Exception:
                pass

        # 2. Exclude submitted problems (fail if API returns None)
        sender_excludes = await self.cf_client.get_user_submitted_problems(sender_handle)
        receiver_excludes = await self.cf_client.get_user_submitted_problems(receiver_handle)
        if sender_excludes is None or receiver_excludes is None:
            return False, "无法获取双方的历史提交记录，请稍后重试。"
        excludes = sender_excludes | receiver_excludes

        # 3. Fetch candidate problems
        problems = await self.cf_client.get_problemset(duel_tag)
        candidates = [
            p
            for p in problems
            if p.get("rating")
            and min_r <= p["rating"] <= max_r
            and f"{p.get('contestId')}{p.get('index')}" not in excludes
        ]

        # Fallback if too strict: do NOT silently discard tag or rating range!
        if not candidates:
            reason_parts = []
            if duel_tag:
                reason_parts.append(f"标签 [{duel_tag}]")
            if duel_rating_range:
                reason_parts.append(f"难度 [{min_r}-{max_r}]")
            filter_desc = "及".join(reason_parts) if reason_parts else f"难度 [{min_r}-{max_r}]"
            return False, f"未找到符合条件（{filter_desc}）且双方未做过的题目，请更换筛选条件重新发起对战。"

        chosen = random.choice(candidates)

        # Step 3: Claim duel in a new transaction with unexpired and pending check
        async with self.session_factory() as session, session.begin():
            existing = await self.get_active_duel_for_user(session, user_id)
            if existing:
                return False, self._busy_message(existing, scene_key)
            if not await self._still_bound(session, sender_id, sender_handle):
                await session.execute(
                    update(CFDuel)
                    .where(CFDuel.id == duel_id, CFDuel.status == "pending")
                    .values(status="canceled")
                )
                return False, "发起者绑定已变更，请重新发起对战。"
            if not await self._still_bound(session, user_id, receiver_handle):
                return False, "绑定已变更，请重新接受对战。"

            claim_now = time.time()
            claim_stmt = (
                update(CFDuel)
                .where(
                    CFDuel.id == duel_id,
                    CFDuel.status == "pending",
                    CFDuel.expires_at > claim_now,
                )
                .values(
                    receiver_id=user_id,
                    receiver_handle=receiver_handle,
                    status="active",
                    problem=chosen,
                    started_at=claim_now,
                )
            )
            claimed = await session.execute(claim_stmt)
            if claimed.rowcount != 1:
                await session.execute(
                    update(CFDuel)
                    .where(CFDuel.id == duel_id, CFDuel.status == "pending", CFDuel.expires_at <= claim_now)
                    .values(status="expired")
                )
                return False, "该对战请求状态已变更、已超时或已被其他人接受。"

        contest_id = chosen.get("contestId")
        index = chosen.get("index")
        name = chosen.get("name")
        rating = chosen.get("rating", "Unrated")
        prob_url = f"https://codeforces.com/problemset/problem/{contest_id}/{index}"

        msg = (
            f"对战开始！\n"
            f"对战双方：{sender_handle} vs {receiver_handle}\n"
            f"题目：CF{contest_id}{index} - {name} (*{rating})\n"
            f"链接：{prob_url}\n\n"
            f"规则：任意一方 AC 后发送 /cf duel finish 结束并结算。\n"
            f"若均未通过或认输可发送 /cf duel giveup。"
        )
        return True, msg

    async def finish(self, context: RequestContext) -> tuple[bool, str]:
        """
        Finish active duel and settle PTT rating atomically.
        """
        user_id = context.actor.id
        now = time.time()

        # Step 1: Read active duel info first without holding a long transaction
        async with self.session_factory() as session:
            stmt = select(CFDuel).where(
                or_(CFDuel.sender_id == user_id, CFDuel.receiver_id == user_id),
                CFDuel.status == "active",
            )
            duel = (await session.scalars(stmt)).first()
            if not duel:
                return False, "你当前没有进行中的对战，无法结算。"

            duel_id = duel.id
            sender_id = duel.sender_id
            receiver_id = duel.receiver_id
            sender_handle = duel.sender_handle
            receiver_handle = duel.receiver_handle
            problem = duel.problem or {}
            contest_id = problem.get("contestId")
            index = problem.get("index")
            prob_rating = problem.get("rating", 1400)
            duel_start_time = duel.started_at or duel.created_at

        # Step 2: Fetch both participants' submission status outside DB transaction
        status_sender = await self.cf_client.get_problem_status(
            sender_handle, contest_id, index, duel_start_time
        )
        status_receiver = await self.cf_client.get_problem_status(
            receiver_handle, contest_id, index, duel_start_time
        )

        if status_sender is None or status_receiver is None:
            return False, "获取提交状态失败，请稍后重试。"

        ac_sender, penalty_sender = status_sender
        ac_receiver, penalty_receiver = status_receiver

        if not ac_sender and not ac_receiver:
            return False, "双方均未通过题目，无法结算。若放弃对战请发送 /cf duel giveup。"

        if ac_sender and not ac_receiver:
            outcome = 0
        elif ac_receiver and not ac_sender:
            outcome = 1
        else:
            if penalty_sender < penalty_receiver:
                outcome = 0
            elif penalty_sender > penalty_receiver:
                outcome = 1
            else:
                outcome = 2

        # Step 3: Atomic state change and PTT settlement inside transaction
        async with self.session_factory() as session, session.begin():
            claim_stmt = (
                update(CFDuel)
                .where(CFDuel.id == duel_id, CFDuel.status == "active")
                .values(status="finished", finished_at=now)
            )
            claimed = await session.execute(claim_stmt)
            if claimed.rowcount != 1:
                return False, "对战状态已发生变化或已被结算，请勿重复结算。"

            duel = await session.get(CFDuel, duel_id)
            if not duel:
                return False, "对战记录不存在。"

            sender_ptt_obj = await session.get(CFUserPtt, sender_id, with_for_update=True)
            if not sender_ptt_obj:
                sender_ptt_obj = CFUserPtt(
                    user_id=sender_id,
                    ptt=0,
                    contest_history=[],
                    created_at=now,
                    updated_at=now,
                )
                session.add(sender_ptt_obj)

            receiver_ptt_obj = await session.get(CFUserPtt, receiver_id, with_for_update=True)
            if not receiver_ptt_obj:
                receiver_ptt_obj = CFUserPtt(
                    user_id=receiver_id,
                    ptt=0,
                    contest_history=[],
                    created_at=now,
                    updated_at=now,
                )
                session.add(receiver_ptt_obj)

            r_a_calc = PttSystem.get_calc_ptt(sender_ptt_obj.ptt, len(sender_ptt_obj.contest_history or []))
            r_b_calc = PttSystem.get_calc_ptt(receiver_ptt_obj.ptt, len(receiver_ptt_obj.contest_history or []))

            delta_a_raw, delta_b_raw = PttSystem.calculate_ptt_change(r_a_calc, r_b_calc, outcome, prob_rating)

            sender_history = list(sender_ptt_obj.contest_history or [])
            receiver_history = list(receiver_ptt_obj.contest_history or [])

            new_ptt_a, delta_a = PttSystem.apply_delta(sender_ptt_obj.ptt, sender_history, delta_a_raw)
            new_ptt_b, delta_b = PttSystem.apply_delta(receiver_ptt_obj.ptt, receiver_history, delta_b_raw)

            sender_history.append(new_ptt_a)
            receiver_history.append(new_ptt_b)

            sender_ptt_obj.ptt = new_ptt_a
            sender_ptt_obj.contest_history = sender_history
            sender_ptt_obj.updated_at = now

            receiver_ptt_obj.ptt = new_ptt_b
            receiver_ptt_obj.contest_history = receiver_history
            receiver_ptt_obj.updated_at = now

            duel.status = "finished"
            duel.outcome = outcome
            duel.sender_ptt_delta = delta_a
            duel.receiver_ptt_delta = delta_b
            duel.finished_at = now

            sender_handle = duel.sender_handle
            receiver_handle = duel.receiver_handle

        winner_desc = "平局"
        if outcome == 0:
            winner_desc = f"{sender_handle} 胜"
        elif outcome == 1:
            winner_desc = f"{receiver_handle} 胜"

        sign_a = f"+{delta_a}" if delta_a > 0 else f"{delta_a}"
        sign_b = f"+{delta_b}" if delta_b > 0 else f"{delta_b}"

        msg = (
            f"对战结束！结果：{winner_desc}\n\n"
            f"[{sender_handle}]: {'AC' if ac_sender else '未通过'}，罚时 {penalty_sender} min，"
            f"PTT: {new_ptt_a} ({sign_a})\n"
            f"[{receiver_handle}]: {'AC' if ac_receiver else '未通过'}，罚时 {penalty_receiver} min，"
            f"PTT: {new_ptt_b} ({sign_b})"
        )
        return True, msg

    async def giveup(self, context: RequestContext) -> tuple[bool, str]:
        """
        Give up active duel or cancel pending duel.
        """
        user_id = context.actor.id
        now = time.time()

        async with self.session_factory() as session, session.begin():
            stmt = (
                select(CFDuel)
                .where(
                    or_(CFDuel.sender_id == user_id, CFDuel.receiver_id == user_id),
                    CFDuel.status.in_(["pending", "active"]),
                )
                .with_for_update()
            )
            duel = (await session.scalars(stmt)).first()
            if not duel:
                return False, "你当前没有进行中或等待中的对战。"

            if duel.status == "pending":
                claim_stmt = (
                    update(CFDuel)
                    .where(CFDuel.id == duel.id, CFDuel.status == "pending")
                    .values(status="canceled")
                )
                claimed = await session.execute(claim_stmt)
                if claimed.rowcount != 1:
                    return False, "对战状态已发生变化。"
                return True, "已取消对战请求。"

            # Active duel: giving up counts as defeat
            claim_stmt = (
                update(CFDuel)
                .where(CFDuel.id == duel.id, CFDuel.status == "active")
                .values(status="finished", finished_at=now)
            )
            claimed = await session.execute(claim_stmt)
            if claimed.rowcount != 1:
                return False, "对战状态已发生变化或已被结算。"

            problem = duel.problem or {}
            prob_rating = problem.get("rating", 1400)

            # If sender gave up, receiver wins (outcome = 1). If receiver gave up, sender wins (outcome = 0).
            outcome = 1 if duel.sender_id == user_id else 0

            sender_ptt_obj = await session.get(CFUserPtt, duel.sender_id, with_for_update=True)
            if not sender_ptt_obj:
                sender_ptt_obj = CFUserPtt(
                    user_id=duel.sender_id,
                    ptt=0,
                    contest_history=[],
                    created_at=now,
                    updated_at=now,
                )
                session.add(sender_ptt_obj)

            receiver_ptt_obj = await session.get(CFUserPtt, duel.receiver_id, with_for_update=True)
            if not receiver_ptt_obj:
                receiver_ptt_obj = CFUserPtt(
                    user_id=duel.receiver_id,
                    ptt=0,
                    contest_history=[],
                    created_at=now,
                    updated_at=now,
                )
                session.add(receiver_ptt_obj)

            r_a_calc = PttSystem.get_calc_ptt(sender_ptt_obj.ptt, len(sender_ptt_obj.contest_history or []))
            r_b_calc = PttSystem.get_calc_ptt(receiver_ptt_obj.ptt, len(receiver_ptt_obj.contest_history or []))

            delta_a_raw, delta_b_raw = PttSystem.calculate_ptt_change(r_a_calc, r_b_calc, outcome, prob_rating)

            sender_history = list(sender_ptt_obj.contest_history or [])
            receiver_history = list(receiver_ptt_obj.contest_history or [])

            new_ptt_a, delta_a = PttSystem.apply_delta(sender_ptt_obj.ptt, sender_history, delta_a_raw)
            new_ptt_b, delta_b = PttSystem.apply_delta(receiver_ptt_obj.ptt, receiver_history, delta_b_raw)

            sender_history.append(new_ptt_a)
            receiver_history.append(new_ptt_b)

            sender_ptt_obj.ptt = new_ptt_a
            sender_ptt_obj.contest_history = sender_history
            sender_ptt_obj.updated_at = now

            receiver_ptt_obj.ptt = new_ptt_b
            receiver_ptt_obj.contest_history = receiver_history
            receiver_ptt_obj.updated_at = now

            duel.status = "finished"
            duel.outcome = outcome
            duel.sender_ptt_delta = delta_a
            duel.receiver_ptt_delta = delta_b
            duel.finished_at = now

            surrenderer = duel.sender_handle if duel.sender_id == user_id else duel.receiver_handle
            winner = duel.receiver_handle if duel.sender_id == user_id else duel.sender_handle

        sign_a = f"+{delta_a}" if delta_a > 0 else f"{delta_a}"
        sign_b = f"+{delta_b}" if delta_b > 0 else f"{delta_b}"

        msg = (
            f"对战结束！{surrenderer} 认输，判定 {winner} 获胜。\n\n"
            f"[{duel.sender_handle}]: PTT: {new_ptt_a} ({sign_a})\n"
            f"[{duel.receiver_handle}]: PTT: {new_ptt_b} ({sign_b})"
        )
        return True, msg
