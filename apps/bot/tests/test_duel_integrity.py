"""Account and duel transitions with the production session expiration policy."""

import asyncio
import time
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, update

from framework.clients.codeforces import CodeforcesClient
from framework.contracts import Actor, RequestContext, SceneKind, SceneRef
from framework.models import CFBinding, CFBindingLog, CFBindingPending, CFDuel, User
from framework.services.cf_binding import CFBindingService
from framework.services.cf_duel import CFDuelService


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
async def test_accept_rechecks_both_accounts_and_timeout(database, service, client, change):
    code = await challenge(service, database)

    async def change_while_fetching(*args):
        async with database() as session, session.begin():
            if change == "expiry":
                await session.execute(update(CFDuel).values(expires_at=time.time() - 1))
            else:
                await session.execute(
                    update(CFBinding).where(CFBinding.user_id == change).values(handle="New")
                )
        return client.get_problemset.return_value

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
