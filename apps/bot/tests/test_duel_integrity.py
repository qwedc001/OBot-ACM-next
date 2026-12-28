"""Account and duel transitions with the production session expiration policy."""

import asyncio
import time
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, update

from framework.clients.codeforces import CodeforcesClient
from framework.contracts import Actor, RequestContext, SceneKind, SceneRef
from framework.models import CFBinding, CFBindingLog, CFBindingPending, CFDuel, CFUserPtt, User
from framework.services.cf_binding import CFBindingService
from framework.services.cf_duel import CFDuelService, PttSystem


def context(name, kind=SceneKind.GROUP, scene="room"):
    return RequestContext(Actor(name, name), SceneRef("test", "bot", kind, scene), "event")


@pytest.fixture
async def client(database):
    database.configure(expire_on_commit=True)
    async with database() as session, session.begin():
        session.add_all([User(id=name) for name in ("red", "blue", "green", "orange")])
    client = AsyncMock(spec=CodeforcesClient)
    client.check_user_exists.return_value = True
    client.validate_submission_ce.return_value = True
    client.get_user_rating.return_value = 1400
    client.get_user_submitted_problems.return_value = set()
    client.get_problemset.return_value = [
        {"contestId": 1200, "index": "A", "name": "Example", "rating": 1400}
    ]
    return client


@pytest.fixture
async def service(database, client):
    async with database() as session, session.begin():
        session.add_all(
            CFBinding(user_id=name, handle=name.title(), created_at=1, updated_at=1)
            for name in ("red", "blue", "green", "orange")
        )
    return CFDuelService(database, client)


async def challenge(service, database, actor="red"):
    assert (await service.challenge(context(actor)))[0]
    async with database() as session:
        return await session.scalar(
            select(CFDuel.pair_code).where(CFDuel.sender_id == actor, CFDuel.status == "pending")
        )


async def test_literal_handle_and_case_insensitive_competing_confirmations(database, client):
    binding = CFBindingService(database, client)
    assert (await binding.start_binding(context("red"), "TeamXTest"))[0]
    assert (await binding.confirm_binding(context("red")))[0]
    for actor, handle in (("blue", "Team_Test"), ("green", "TEAM_TEST")):
        assert (await binding.start_binding(context(actor), handle))[0]

    outcomes = await asyncio.gather(*(binding.confirm_binding(context(i)) for i in ("blue", "green")))
    assert sum(ok for ok, _ in outcomes) == 1
    assert await binding.get_user_by_handle("team_test") in {"blue", "green"}
    assert await binding.get_user_by_handle("TEAMxtest") == "red"
    async with database() as session:
        assert len((await session.scalars(select(CFBindingLog))).all()) == 2


@pytest.mark.parametrize("during_check", ["replaced", "expired", "canceled", "restarted"])
async def test_confirmation_consumes_only_the_verified_application(database, client, during_check):
    binding = CFBindingService(database, client)
    actor = context("red")
    assert (await binding.start_binding(actor, "Alpha"))[0]

    async def verify(**_):
        if during_check == "expired":
            async with database() as session, session.begin():
                await session.execute(update(CFBindingPending).values(expires_at=time.time() - 1))
        elif during_check == "canceled":
            await binding.unbind(actor)
        else:
            assert (await binding.start_binding(actor, "Beta" if during_check == "replaced" else "Alpha"))[0]
        return True

    client.validate_submission_ce.side_effect = verify
    assert not (await binding.confirm_binding(actor))[0]
    assert await binding.get_bound_handle("red") is None
    pending = await binding.get_pending_binding("red")
    if during_check in {"replaced", "restarted"}:
        assert pending.handle == ("Beta" if during_check == "replaced" else "Alpha")
    else:
        assert pending is None


@pytest.mark.parametrize("kind", [SceneKind.DIRECT, SceneKind.C2C, SceneKind.WEB, SceneKind.JOB])
async def test_only_shared_scenes_can_start_duels(database, service, kind):
    assert not (await service.challenge(context("red", kind)))[0]
    assert not (await service.accept(context("blue", kind), "111111"))[0]
    async with database() as session:
        assert await session.scalar(select(CFDuel)) is None


async def test_unbinding_cancels_pending_challenge(database, service, client):
    code = await challenge(service, database)
    binding = CFBindingService(database, client)
    assert (await binding.unbind(context("red")))[0]
    assert (await binding.start_binding(context("red"), "NewRed"))[0]
    assert (await binding.confirm_binding(context("red")))[0]
    assert not (await service.accept(context("blue"), code))[0]
    client.get_user_rating.assert_not_awaited()
    assert (await service.challenge(context("red")))[0]


@pytest.mark.parametrize("change", ["red", "blue", "expiry"])
@pytest.mark.parametrize("available", [True, False])
async def test_accept_rechecks_both_accounts_and_timeout(database, service, client, change, available):
    code = await challenge(service, database)

    async def change_while_fetching(*args):
        async with database() as session, session.begin():
            if change == "expiry":
                await session.execute(update(CFDuel).values(expires_at=time.time() - 1))
            else:
                await session.execute(
                    update(CFBinding).where(CFBinding.user_id == change).values(handle="New")
                )
        return client.get_problemset.return_value if available else []

    client.get_problemset.side_effect = change_while_fetching
    assert not (await service.accept(context("blue"), code))[0]
    async with database() as session:
        duel = await session.scalar(select(CFDuel))
        assert duel.status == {"red": "canceled", "blue": "pending", "expiry": "expired"}[change]
        assert duel.receiver_id is None


async def test_simultaneous_challenge_and_accept_only_occupy_one_duel(service, database):
    attempts = await asyncio.gather(*(service.challenge(context("red")) for _ in range(2)))
    assert sum(ok for ok, _ in attempts) == 1
    async with database() as session:
        red_code = await session.scalar(select(CFDuel.pair_code))
    green_code = await challenge(service, database, "green")
    attempts = await asyncio.gather(
        *(service.accept(context("blue"), code) for code in (red_code, green_code))
    )
    assert sum(ok for ok, _ in attempts) == 1
    async with database() as session:
        assigned = (await session.scalars(select(CFDuel).where(CFDuel.receiver_id == "blue"))).all()
        assert len(assigned) == 1


async def test_same_challenge_can_only_be_claimed_once(service, database):
    code = await challenge(service, database)
    attempts = await asyncio.gather(*(service.accept(context(i), code) for i in ("blue", "green")))
    assert sum(ok for ok, _ in attempts) == 1


async def test_cross_scene_does_not_repeat_pairing_code(service, database):
    code = await challenge(service, database)
    ok, msg = await service.challenge(context("red", scene="other"))
    assert not ok and code not in msg


async def test_binding_existence_checks_can_finish_out_of_order(database, client):
    binding = CFBindingService(database, client)
    actor = context("red")

    async def check_user(handle):
        if handle == "First":
            assert (await binding.start_binding(actor, "Second"))[0]
        return True

    client.check_user_exists.side_effect = check_user
    assert not (await binding.start_binding(actor, "First"))[0]
    assert (await binding.get_pending_binding("red")).handle == "Second"


async def test_pair_codes_skip_previously_used_values(database, service, monkeypatch):
    codes = iter(["a1b2c3", "a1b2c3", "d4e5f6"])
    monkeypatch.setattr("framework.services.cf_duel.secrets.token_hex", lambda _: next(codes))
    assert await challenge(service, database) == "A1B2C3"
    assert (await service.giveup(context("red")))[0]
    assert await challenge(service, database) == "D4E5F6"


async def start(service, database):
    code = await challenge(service, database)
    ok, msg = await service.accept(context("blue"), code)
    assert ok and "判负" in msg and "PTT" in msg
    return code


async def verify_result(database, expected, message):
    async with database() as session:
        duel = await session.scalar(select(CFDuel))
        assert duel.status == "finished" and duel.outcome == expected
        assert duel.finished_at >= duel.started_at
        for name, delta in (("red", duel.sender_ptt_delta), ("blue", duel.receiver_ptt_delta)):
            player = await session.get(CFUserPtt, name)
            assert player.contest_history == [player.ptt] == [delta]
            line = next(line for line in message.splitlines() if line.startswith(f"[{name.title()}]"))
            assert f"PTT: {player.ptt} " in line


@pytest.mark.parametrize(("actor", "winner"), [("red", 1), ("blue", 0)])
async def test_forfeit_reply_after_commit_matches_the_ledger(service, database, actor, winner):
    await start(service, database)
    ok, msg = await service.giveup(context(actor))
    assert ok and f"{actor.title()} 认输" in msg
    assert not (await service.giveup(context(actor)))[0]
    assert not (await service.finish(context(actor)))[0]
    await verify_result(database, winner, msg)


@pytest.mark.parametrize(
    ("scores", "outcome"),
    [
        ([(True, 5), (False, 0)], 0),
        ([(False, 0), (True, 5)], 1),
        ([(True, 5), (True, 6)], 0),
        ([(True, 6), (True, 5)], 1),
        ([(True, 5), (True, 5)], 2),
    ],
)
async def test_expired_orm_fields_not_used_in_finished_reply(service, client, database, scores, outcome):
    await start(service, database)
    client.get_problem_status.side_effect = scores
    ok, msg = await service.finish(context("red"))
    assert ok and ("平局" in msg) == (outcome == 2)
    assert not (await service.finish(context("blue")))[0]
    await verify_result(database, outcome, msg)


async def test_racing_finish_and_forfeit_commit_only_one_result(service, client, database):
    await start(service, database)
    paused, resume = asyncio.Event(), asyncio.Event()

    async def status(*args):
        paused.set()
        await resume.wait()
        return True, 5

    client.get_problem_status.side_effect = status
    finishing = asyncio.create_task(service.finish(context("red")))
    await asyncio.wait_for(paused.wait(), timeout=5)
    first, second = await asyncio.gather(service.giveup(context("blue")), service.giveup(context("red")))
    resume.set()
    assert not (await finishing)[0]
    assert first[0] != second[0]
    await verify_result(database, 0 if first[0] else 1, first[1] if first[0] else second[1])


async def test_failure_while_processing_second_player_rolls_back_everything(service, database, monkeypatch):
    await start(service, database)
    apply = PttSystem.apply_delta
    calls = 0

    def fail_second(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("synthetic failure")
        return apply(*args)

    monkeypatch.setattr(PttSystem, "apply_delta", staticmethod(fail_second))
    with pytest.raises(RuntimeError, match="synthetic failure"):
        await service.giveup(context("blue"))
    async with database() as session:
        duel = await session.scalar(select(CFDuel))
        assert duel.status == "active" and duel.outcome is None
        assert await session.scalar(select(CFUserPtt)) is None
    ok, msg = await service.giveup(context("blue"))
    assert ok
    await verify_result(database, 0, msg)


async def test_wrong_scene_cannot_finish_or_cancel(service, client, database):
    code = await challenge(service, database)
    other = context("red", scene="other")
    assert not (await service.giveup(other))[0]
    assert (await service.accept(context("blue"), code))[0]
    assert not (await service.finish(other))[0]
    assert not (await service.giveup(other))[0]
    client.get_problem_status.assert_not_awaited()
    assert (await service.giveup(context("red")))[0]


async def test_expired_invitation_is_not_a_forfeit(service, database):
    await challenge(service, database)
    async with database() as session, session.begin():
        await session.execute(update(CFDuel).values(expires_at=time.time() - 1))
    assert not (await service.giveup(context("red")))[0]
    async with database() as session:
        assert (await session.scalar(select(CFDuel))).status == "expired"
        assert await session.scalar(select(CFUserPtt)) is None
    assert (await service.challenge(context("red")))[0]


async def test_no_ac_warns_that_forfeiting_changes_ratings(service, client, database):
    await start(service, database)
    client.get_problem_status.return_value = (False, 0)
    ok, msg = await service.finish(context("blue"))
    assert not ok and "判负" in msg and "PTT" in msg
    async with database() as session:
        assert (await session.scalar(select(CFDuel))).status == "active"
        assert await session.scalar(select(CFUserPtt)) is None


async def test_missing_page_defers_then_complete_window_finds_earliest_ac(service, database):
    await start(service, database)
    async with database() as session, session.begin():
        await session.execute(update(CFDuel).values(started_at=1000.5))

    def submission(at, index="A"):
        return {"id": at, "creationTimeSeconds": at, "problem": {"index": index}, "verdict": "OK"}

    red = [submission(at, "B") for at in range(1200, 1100, -1)] + [submission(1060)]
    blue = [submission(1120)]
    fail = True

    async def api(method, **params):
        offset = params["from"] - 1
        if fail and offset > 0:
            raise TimeoutError
        rows = red if params["handle"] == "Red" else blue
        return rows[offset : offset + params["count"]]

    service.cf_client = CodeforcesClient(None, interval=0)
    service.cf_client._api = api
    assert not (await service.finish(context("red")))[0]
    async with database() as session:
        assert (await session.scalar(select(CFDuel))).status == "active"
        assert await session.scalar(select(CFUserPtt)) is None
    fail = False
    ok, msg = await service.finish(context("red"))
    assert ok and "Red 胜" in msg and "罚时 1 min" in msg
    await verify_result(database, 0, msg)


@pytest.mark.parametrize("change", ["rebind", "busy", "expiry", "claimed", "reopened", "unchanged"])
async def test_empty_selection_rechecks_the_invitation(database, service, client, change):
    code = await challenge(service, database)
    replacement = None

    async def history(handle):
        # Only the original receiver has seen the single available problem.
        return {"1200A"} if handle == "Blue" else set()

    async def while_fetching(*_):
        nonlocal replacement
        client.get_problemset.side_effect = None
        if change == "rebind":
            binding = CFBindingService(database, client)
            actor = context("blue")
            assert (await binding.unbind(actor))[0]
            assert (await binding.start_binding(actor, "NewBlue"))[0]
            assert (await binding.confirm_binding(actor))[0]
        elif change == "busy":
            replacement = await challenge(service, database, "blue")
        elif change == "expiry":
            async with database() as session, session.begin():
                await session.execute(
                    update(CFDuel).where(CFDuel.pair_code == code).values(expires_at=time.time() - 1)
                )
        elif change == "claimed":
            assert (await service.accept(context("green"), code))[0]
        elif change == "reopened":
            assert (await service.giveup(context("red")))[0]
            replacement = await challenge(service, database)
        return client.get_problemset.return_value

    client.get_user_submitted_problems.side_effect = history
    client.get_problemset.side_effect = while_fetching
    ok, _ = await service.accept(context("blue"), code)
    assert not ok
    async with database() as session:
        duel = await session.scalar(select(CFDuel).where(CFDuel.pair_code == code))
        expected = {
            "rebind": "pending",
            "busy": "pending",
            "expiry": "expired",
            "claimed": "active",
            "reopened": "canceled",
            "unchanged": "canceled",
        }[change]
        assert duel.status == expected
        assert duel.receiver_id == ("green" if change == "claimed" else None)
        assert await session.scalar(select(CFUserPtt)) is None
        if replacement:
            state = await session.scalar(select(CFDuel.status).where(CFDuel.pair_code == replacement))
            assert state == "pending"

    if change in {"rebind", "busy"}:
        next_actor = "blue" if change == "rebind" else "green"
        assert (await service.accept(context(next_actor), code))[0]
    if change in {"expiry", "unchanged"}:
        assert await challenge(service, database) != code
