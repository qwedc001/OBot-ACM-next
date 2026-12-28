"""Codeforces 1v1 duel service and PTT rating settlement."""

import logging
import random
import secrets
import time
from collections.abc import Callable

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..clients import http
from ..clients.codeforces import CodeforcesClient
from ..contracts import RequestContext, SceneKind
from ..models import CFBinding, CFDuel, CFUserPtt
from ..profiles import ProfileNotFound
from .base import Service
from .cf_problem import CFProblemService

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
    dependencies = ("clients.codeforces", "cf_problem")

    @classmethod
    def build(cls, container):
        return cls(container.session_factory, container.clients.codeforces, container.cf_problem)

    def __init__(
        self,
        session_factory: Callable[[], AsyncSession],
        cf_client: CodeforcesClient,
        problems: CFProblemService | None = None,
    ):
        self.problems = problems or CFProblemService(cf_client)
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
            .where(CFDuel.sender_id == user_id, CFDuel.status == "pending", CFDuel.expires_at <= time.time())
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
        *,
        newer_only: bool = False,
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

        if tag and len(tag) > 64:
            return False, "题目标签过长，请限制在 64 个字符内。"
        try:
            tag = await self.problems.resolve_tag(tag)
        except (http.UpstreamError, ValueError) as error:
            return False, str(error)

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
                # A pending duel has no problem yet. Carry the optional filter
                # until the same transaction that claims the duel stores its pick.
                problem={"newer_only": True} if newer_only else None,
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
            newer_only = bool((duel.problem or {}).get("newer_only"))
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
        try:
            problems = await self.cf_client.get_problemset(duel_tag)
        except (http.UpstreamError, ProfileNotFound, TimeoutError):
            return False, "获取 Codeforces 题目列表失败，请稍后重试。"
        candidates = [
            p
            for p in problems
            if p.get("rating")
            and (not newer_only or (isinstance(p.get("contestId"), int) and p["contestId"] >= 1000))
            and min_r <= p["rating"] <= max_r
            and f"{p.get('contestId')}{p.get('index')}" not in excludes
        ]

        # Fallback if too strict: do NOT silently discard tag or rating range!
        if not candidates:
            # A concurrent acceptance may have claimed this exact invitation.
            async with self.session_factory() as session, session.begin():
                changed = await session.execute(
                    update(CFDuel)
                    .where(CFDuel.id == duel_id, CFDuel.status == "pending")
                    .values(status="canceled")
                )
                if changed.rowcount != 1:
                    return False, "对战状态已发生变化。"
            reason_parts = []
            if duel_tag:
                reason_parts.append(f"标签 [{duel_tag}]")
            if newer_only:
                reason_parts.append("比赛编号 ≥ 1000")
            if duel_rating_range:
                reason_parts.append(f"难度 [{min_r}-{max_r}]")
            filter_desc = "及".join(reason_parts) if reason_parts else f"难度 [{min_r}-{max_r}]"
            return False, f"未找到符合条件（{filter_desc}）且双方未做过的题目，已取消邀请，请更换筛选条件重新发起对战。"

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
            f"发送 /cf duel giveup 会认输判负并结算双方 PTT。"
        )
        return True, msg

    @staticmethod
    def _in_scene(context: RequestContext):
        return select(CFDuel).where(
            CFDuel.scene == context.scene.key,
            or_(CFDuel.sender_id == context.actor.id, CFDuel.receiver_id == context.actor.id),
        )

    async def finish(self, context: RequestContext) -> tuple[bool, str]:
        """Read a single duel, fetch scores without locks and conditionally settle that duel."""
        async with self.session_factory() as session:
            duel = await session.scalar(self._in_scene(context).where(CFDuel.status == "active"))
            if not duel:
                return False, "当前场景没有你正在进行的对战，无法结算。"

            duel_id = duel.id
            sender_handle = duel.sender_handle
            receiver_handle = duel.receiver_handle
            problem = duel.problem or {}
            contest_id = problem.get("contestId")
            index = problem.get("index")
            if not duel.receiver_id or not receiver_handle or not contest_id or not index:
                return False, "对战信息不完整，暂时无法结算。"
            started = duel.started_at if duel.started_at is not None else duel.created_at

        sender = await self.cf_client.get_problem_status(sender_handle, contest_id, index, started)
        receiver = await self.cf_client.get_problem_status(receiver_handle, contest_id, index, started)
        if sender is None or receiver is None:
            return False, "提交记录不完整或评测尚未结束，未结算，请稍后重试。"
        if not sender[0] and not receiver[0]:
            return False, "双方均未通过题目，无法结算。发送 /cf duel giveup 会认输判负并结算双方 PTT。"

        if sender[0] != receiver[0]:
            outcome = 0 if sender[0] else 1
        elif sender[1] == receiver[1]:
            outcome = 2
        else:
            outcome = 0 if sender[1] < receiver[1] else 1
        return await self._settle(duel_id, outcome, (sender, receiver))

    async def giveup(self, context: RequestContext) -> tuple[bool, str]:
        """Cancel a pending invitation or forfeit an active duel in its original scene."""
        async with self.session_factory() as session, session.begin():
            duel = await session.scalar(
                self._in_scene(context).where(CFDuel.status.in_(["pending", "active"]))
            )
            if not duel:
                return False, "当前场景没有你进行中或等待中的对战。"

            if duel.status == "pending":
                expired = duel.expires_at <= time.time()
                claimed = await session.execute(
                    update(CFDuel)
                    .where(CFDuel.id == duel.id, CFDuel.status == "pending")
                    .values(status="expired" if expired else "canceled")
                )
                if claimed.rowcount != 1:
                    return False, "对战状态已发生变化。"
                if expired:
                    return False, "对战请求已超时。"
                return True, "已取消对战请求。"

            if not duel.receiver_id or not duel.receiver_handle:
                return False, "对战信息不完整，暂时无法结算。"
            duel_id = duel.id
            outcome = 1 if duel.sender_id == context.actor.id else 0
        return await self._settle(duel_id, outcome)

    async def _settle(
        self,
        duel_id: str,
        outcome: int,
        scores: tuple[tuple[bool, int], tuple[bool, int]] | None = None,
    ) -> tuple[bool, str]:
        """Claim once and commit both ratings, history and outcome in one transaction."""
        async with self.session_factory() as session, session.begin():
            now = time.time()
            duel = await session.scalar(
                update(CFDuel)
                .where(CFDuel.id == duel_id, CFDuel.status == "active")
                .values(status="finished", finished_at=now, outcome=outcome)
                .returning(CFDuel)
            )
            if duel is None:
                return False, "对战状态已发生变化或已被结算，请勿重复结算。"

            players = []
            for user_id in (duel.sender_id, duel.receiver_id):
                player = await session.get(CFUserPtt, user_id, with_for_update=True)
                if not player:
                    player = CFUserPtt(
                        user_id=user_id, ptt=0, contest_history=[], created_at=now, updated_at=now
                    )
                    session.add(player)
                players.append(player)

            rating_a, rating_b = (
                PttSystem.get_calc_ptt(player.ptt, len(player.contest_history or [])) for player in players
            )
            difficulty = (duel.problem or {}).get("rating") or PttSystem.BASE_RATING
            changes = PttSystem.calculate_ptt_change(rating_a, rating_b, outcome, difficulty)

            # Prepare all reply text while ORM fields are live. Returning through
            # session.begin() ensures commit errors never produce a success reply.
            handles = (duel.sender_handle, duel.receiver_handle)
            if scores is None:
                result = f"{handles[1 - outcome]} 认输，判定 {handles[outcome]} 获胜。"
            else:
                winner = "平局" if outcome == 2 else f"{handles[outcome]} 胜"
                result = f"结果：{winner}"

            lines = [f"对战结束！{result}", ""]
            deltas = []
            for i, player in enumerate(players):
                history = player.contest_history or []
                player.ptt, delta = PttSystem.apply_delta(player.ptt, history, changes[i])
                player.contest_history = [*history, player.ptt]
                player.updated_at = now
                deltas.append(delta)

                score_text = ""
                if scores is not None:
                    ac, minutes = scores[i]
                    score_text = f"{'AC' if ac else '未通过'}，罚时 {minutes} min，"
                sign = f"+{delta}" if delta > 0 else str(delta)
                lines.append(f"[{handles[i]}]: {score_text}PTT: {player.ptt} ({sign})")

            duel.sender_ptt_delta, duel.receiver_ptt_delta = deltas
            return True, "\n".join(lines)
