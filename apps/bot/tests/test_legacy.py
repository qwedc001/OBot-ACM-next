"""Synthetic old files, real ORM, confirmed board scopes and a disposable candidate."""

import json
import os
import shutil
import sqlite3
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image
from sqlalchemy import URL, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from framework.contracts import Role
from framework.legacy import Conflict, _expected_schema, rehearse
from framework.models import BoardSnapshot, CFBinding, CFBindingLog, CFDuel, CFUserPtt, Identity, User
from framework.services.cf_duel import CFDuelService
from framework.services.curation import CurationService

from .conftest import ROOT
from .test_boards import bind, context, service
from .test_cf_duel import make_context

DAY = "2025-03-05"
PHOTO = "a" * 32 + ".gif"
OLD = "b" * 32 + ".gif"


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def player(status, handle, history):
    return {
        "establish_binding_time": 1700000000,
        "bind_status": status,
        "handle": handle,
        "ptt": history[-1],
        "contest_history": history,
    }


@pytest.fixture
async def stage(database, tmp_path):
    # The shared ORM fixture builds tables directly. Give it the migration stamp a real upgrade writes.
    with closing(sqlite3.connect(tmp_path / "test.sqlite3")) as db, db:
        db.execute("CREATE TABLE alembic_version (version_num TEXT PRIMARY KEY)")
        db.execute("INSERT INTO alembic_version VALUES (?)", (_expected_schema()[0],))
    lib = tmp_path / "lib"
    config = tmp_path / "plan.json"
    users = {
        key: f"qq:bot:c2c_user:{value}"
        for key, value in zip("ABCD", ("user", "root", "third", "fourth"), strict=True)
    }
    async with database() as session, session.begin():
        session.add_all([User(id="third"), User(id="fourth")])
    async with database() as session, session.begin():
        session.add_all([Identity(key=key, user_id=key.rsplit(":", 1)[1]) for key in users.values()])
    players = {
        "A": player(2, "writer_1", [455, 830]),
        "B": player(2, "writer_2", [550, 870]),
        "C": player(1, "pending", [420]),
        "D": player(0, "old", [510]),
    }
    write(lib / "Duel/codeforces.json", players)
    admin = context(role=Role.GROUP_ADMIN, group="room")
    boards = service(database, tmp_path)
    await bind(boards)
    await bind(boards, admin)
    await boards.confirm(admin, "xxxOJ")
    targets = [await boards.choose(ctx) for ctx in (context(), admin)]
    plan = {
        "users": users,
        "boards": {
            "school_1": [
                {field: getattr(board, field) for field in ("id", "host", "scope", "revision")}
                for board in targets
            ]
        },
    }
    write(config, plan)
    daily = {
        "rankings": [{"user_name": "队员", "uid": "42", "accepted": "3", "rank": "1", "unrated": True}],
        "submissions": [
            {
                "user": {"uid": 42, "name": "队员", "mail": "private-mail"},
                "verdict": "Accepted",
                "at": 1741140000,
                "score": 100,
                "problem_name": "题目",
            }
        ],
        "credentials": "must-not-copy",
    }
    write(lib / f"Peeper-Board-Generator/data/school_1-{DAY}.json", daily)
    contest = {
        "name": "周赛",
        "platform": "OJ",
        "abbr": "周",
        "start_time": 1741140000,
        "duration": 7200,
        "supplement": "线上",
        "extension": 1,
    }
    write(lib / "Contest-List-Renderer/manual_contests.json", [contest])
    gallery = lib / "Pick-One"
    write(gallery / "config.json", {"cats": {"id": "猫", "key": ["猫"]}})
    write(
        gallery / "cats/parser.json",
        {
            PHOTO: {
                "ocr_text": "描述",
                "comments": ["好", "赞"],
                "likes": 7,
                "pickup_times": 4,
                "other": True,
            },
            OLD: "早期描述",
        },
    )
    (gallery / "__AUDIT__/cats").mkdir(parents=True)
    for filename in (gallery / "cats" / PHOTO, gallery / "cats" / OLD, gallery / "__AUDIT__/cats" / PHOTO):
        Image.new("RGB", (2, 2)).save(filename)
    return SimpleNamespace(
        lib=lib,
        config=config,
        source=tmp_path / "test.sqlite3",
        output=tmp_path / "candidate.db",
        plan=plan,
        players=players,
        targets=targets,
    )


async def test_rehearsal_replay_and_real_services(stage, database, tmp_path):
    lib, source, output = stage.lib, stage.source, stage.output
    before = {p: p.read_bytes() for p in (source, *lib.rglob("*")) if p.is_file()}
    summary = rehearse(lib, source, stage.config)
    assert not output.exists()
    assert summary == {
        "players": 4,
        "bindings": 2,
        "pending_skipped": 1,
        "history": 6,
        "source_days": 1,
        "snapshots": 2,
        "contests": 1,
        "categories": 1,
        "images": 2,
        "audit": 1,
        "descriptions": 2,
        "likes": 7,
        "comments": 2,
        "pickups": 4,
        "missing_metadata": 0,
    }
    assert rehearse(lib, source, stage.config, output) == summary
    with pytest.raises(FileExistsError):
        rehearse(lib, source, stage.config, output)
    assert rehearse(lib, output, stage.config) == dict(summary, reused_players=4, reused_snapshots=2)
    assert all(p.read_bytes() == value for p, value in before.items())

    engine = create_async_engine(URL.create("sqlite+aiosqlite", database=str(output)))
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions() as session:
            assert await session.scalar(select(func.count()).select_from(CFBindingLog)) == 2
            for uid, ptt in (("third", 420), ("fourth", 510)):
                assert await session.get(CFBinding, uid) is None
                assert (await session.get(CFUserPtt, uid)).ptt == ptt
        boards = service(sessions, tmp_path)
        for ctx, old in zip((context(), context(group="room")), stage.targets, strict=True):
            current = await boards.choose(ctx)
            assert current.credentials == old.credentials and current.push_target is None
            payload = (await boards.snapshot(current, DAY, historical=True))["payload"]
            assert payload["rankings"][0]["user"] == {"uid": "42", "name": "队员", "register_at": 0}
            assert payload["rankings"][0]["unrated"] is False
            assert payload["submissions"][0]["problem_id"] == ""
            assert "private-mail" not in str(payload) and "must-not-copy" not in str(payload)
        assert not await boards.configs(context(ROOT))
        assert not await boards.configs(context(group="other"))
        boards.hydro.daily.assert_not_called()
        for folder in ("Contest-List-Renderer", "Pick-One"):
            shutil.copytree(lib / folder, tmp_path / "curation" / folder)
        curation = CurationService(sessions, tmp_path)
        assert curation.contestlist.load()[0].extra == {"extension": 1}
        assert curation.pickone.get_image_stat("cats", PHOTO).extra == {"other": True}
        assert curation.pickone.get_image_stat("cats", OLD).ocr_text == "早期描述"
        assert not curation.group_pickone("room").load_categories()

        client = AsyncMock()
        client.get_user_rating.return_value = 1500
        client.get_user_submitted_problems.return_value = set()
        client.get_problemset.return_value = [{"contestId": 999, "index": "A", "name": "A", "rating": 1500}]
        client.get_problem_status.side_effect = [(True, 5), (False, 0)]
        duel = CFDuelService(sessions, client)
        a, b = make_context("user"), make_context("root")
        assert (await duel.challenge(a))[0]
        async with sessions() as session:
            code = await session.scalar(select(CFDuel.pair_code))
        assert (await duel.accept(b, code))[0]
        assert (await duel.finish(a))[0]
        assert not (await duel.finish(b))[0]
        for uid, prior in (("user", [455, 830]), ("root", [550, 870])):
            score, history = await duel.get_user_ptt(uid)
            assert history == [*prior, score]
        with pytest.raises(Conflict, match="冲突"):
            rehearse(lib, output, stage.config)
    finally:
        await engine.dispose()
    # Revert the rehearsal by discarding only the candidate.
    output.unlink()
    async with database() as original:
        for table in (CFUserPtt, CFBinding, BoardSnapshot):
            assert not await original.scalar(select(func.count()).select_from(table))


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "unknown",
        "same",
        "handle",
        "history",
        "scope",
        "host",
        "revision",
        "unowned",
        "parser",
        "contests",
    ],
)
async def test_conflicts_never_publish_partial_data(stage, case):
    plan = stage.plan
    if case == "missing":
        del plan["users"]["D"]
    elif case == "unknown":
        plan["users"]["A"] = "qq:other:c2c_user:user"
    elif case == "same":
        plan["users"]["C"] = plan["users"]["B"]
    elif case == "handle":
        stage.players["B"]["handle"] = "WRITER_1"
    elif case == "history":
        stage.players["C"]["ptt"] += 1
    elif case in ("scope", "host", "revision"):
        plan["boards"]["school_1"][1][case] = "stale"
    elif case == "unowned":
        plan["boards"].clear()
    elif case == "parser":
        (stage.lib / "Pick-One/cats" / OLD).unlink()
    elif case == "contests":
        file = stage.lib / "Contest-List-Renderer/manual_contests.json"
        write(file, json.loads(file.read_text()) * 2)
    write(stage.config, plan)
    write(stage.lib / "Duel/codeforces.json", stage.players)
    with pytest.raises(Conflict) as exc:
        rehearse(stage.lib, stage.source, stage.config, stage.output)
    assert "writer" not in str(exc.value) and "qq:" not in str(exc.value)
    assert not stage.output.exists()


async def test_reject_duplicate_mappings_and_corrupt_media(stage):
    valid = stage.config.read_text()
    stage.config.write_text('{"users": {}, "users": {}, "boards": {}}')
    with pytest.raises(Conflict, match="重复键"):
        rehearse(stage.lib, stage.source, stage.config)
    stage.config.write_text(valid)
    (stage.lib / "Pick-One/cats" / PHOTO).write_bytes(b"invalid")
    with pytest.raises(Conflict, match="媒体"):
        rehearse(stage.lib, stage.source, stage.config, stage.output)
    assert not stage.output.exists()


async def test_pickone_uses_gif_suffix_for_unmodified_attachments(stage):
    gallery = stage.lib / "Pick-One"
    for name, fmt in ((gallery / "cats" / PHOTO, "PNG"), (gallery / "__AUDIT__/cats" / PHOTO, "JPEG")):
        Image.new("RGB", (4, 3)).save(name, format=fmt)
    before = {path: path.read_bytes() for path in gallery.rglob("*.gif")}
    counts = rehearse(stage.lib, stage.source, stage.config)
    assert counts["images"] == 2 and counts["audit"] == 1
    assert all(path.read_bytes() == raw for path, raw in before.items())


async def test_pickone_rejects_media_that_cannot_be_sent(stage, monkeypatch):
    from framework.curation.pickone import chat

    monkeypatch.setattr(chat, "MAX_IMAGE_BYTES", 8)
    with pytest.raises(Conflict, match="媒体"):
        rehearse(stage.lib, stage.source, stage.config, stage.output)
    assert not stage.output.exists()


async def test_no_silent_skip_of_unrecognised_board_files(stage):
    path = stage.lib / "Peeper-Board-Generator/data/school_1-2025-3-3.json"
    write(path, {"rankings": [], "submissions": []})
    with pytest.raises(Conflict, match="快照"):
        rehearse(stage.lib, stage.source, stage.config, stage.output)
    assert not stage.output.exists()


async def test_no_implicit_rebinding_after_unbind(stage, database):
    async with database() as session, session.begin():
        session.add(CFBindingLog(user_id="user", handle="writer_1", action="unbind", created_at=1.0))
    with pytest.raises(Conflict, match="绑定历史"):
        rehearse(stage.lib, stage.source, stage.config, stage.output)
    assert not stage.output.exists()


async def test_snapshot_replay_never_overwrites_a_newer_day(stage):
    rehearse(stage.lib, stage.source, stage.config, stage.output)
    file = stage.lib / f"Peeper-Board-Generator/data/school_1-{DAY}.json"
    raw = json.loads(file.read_text())
    raw["rankings"][0]["accepted"] = "4"
    write(file, raw)
    before = stage.output.read_bytes()
    with pytest.raises(Conflict, match="快照"):
        rehearse(stage.lib, stage.output, stage.config)
    assert stage.output.read_bytes() == before


@pytest.mark.parametrize(
    "damage", ["empty", "unrelated", "unstamped", "old", "missing-table", "missing-column"]
)
async def test_empty_mappings_still_require_current_database(stage, tmp_path, damage):
    write(stage.lib / "Duel/codeforces.json", {})
    write(stage.config, {"users": {}, "boards": {}})
    (stage.lib / f"Peeper-Board-Generator/data/school_1-{DAY}.json").unlink()
    assert rehearse(stage.lib, stage.source, stage.config)["images"] == 2

    damaged = tmp_path / "wrong.db"
    if damage in {"empty", "unrelated"}:
        damaged.touch()
    else:
        shutil.copyfile(stage.source, damaged)
    sql = {
        "unrelated": "CREATE TABLE wrong(name TEXT)",
        "unstamped": "DROP TABLE alembic_version",
        "old": "UPDATE alembic_version SET version_num = 'old'",
        "missing-table": "DROP TABLE bot_cf_user_ptt",
        "missing-column": "ALTER TABLE bot_cf_user_ptt RENAME COLUMN ptt TO wrong",
    }
    if damage in sql:
        with closing(sqlite3.connect(damaged)) as db, db:
            db.execute(sql[damage])
    original = damaged.read_bytes()
    for output in (None, stage.output):
        with pytest.raises(Conflict, match="基线"):
            rehearse(stage.lib, damaged, stage.config, output)
        assert damaged.read_bytes() == original
        assert not stage.output.exists()


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("Contest-List-Renderer/manual_contests.json", "  \n"),
        ("Contest-List-Renderer/manual_contests.json", '[{"name":"a","name":"b"}]'),
        ("Pick-One/config.json", '{"cats":{},"cats":{}}'),
        ("Pick-One/cats/parser.json", '{"x.gif":{"likes":0,"likes":1}}'),
        ("Pick-One/unknown/parser.json", '{"lost.gif":"keep me"}'),
        ("Pick-One/cats/parser.json", '{"lost":"keep me"}'),
        ("Pick-One/cats/parser.json", '{"lost.gif":null}'),
    ],
)
async def test_inventory_rejects_silent_data_loss(stage, name, content):
    file = stage.lib / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content)
    with pytest.raises(Conflict):
        rehearse(stage.lib, stage.source, stage.config, stage.output)
    assert file.read_text() == content
    assert not stage.output.exists()


async def test_capture_time_is_part_of_snapshot_identity(stage, tmp_path):
    file = stage.lib / f"Peeper-Board-Generator/data/school_1-{DAY}.json"
    original = 1741190700
    os.utime(file, (original, original))
    rehearse(stage.lib, stage.source, stage.config, stage.output)
    original_bytes = stage.output.read_bytes()
    os.utime(file, (original + 300, original + 300))
    replay = tmp_path / "replay.sqlite"
    with pytest.raises(Conflict, match="快照"):
        rehearse(stage.lib, stage.output, stage.config, replay)
    assert stage.output.read_bytes() == original_bytes
    assert not replay.exists()
    rehearse(stage.lib, stage.source, stage.config, replay)
    with closing(sqlite3.connect(replay)) as db:
        assert db.execute("SELECT DISTINCT captured_at FROM bot_board_snapshots").fetchall() == [
            (original + 300,)
        ]


async def test_null_problem_id_keeps_title_fallback_and_marks_wrong_date(stage):
    file = stage.lib / f"Peeper-Board-Generator/data/school_1-{DAY}.json"
    data = json.loads(file.read_text())
    first = data["submissions"][0]
    data["submissions"].extend(
        [
            dict(first, problem_id=None, problem_name="另一个题目", at=first["at"] + 31 * 86400),
            dict(first, problem_id=0),
        ]
    )
    write(file, data)
    counts = rehearse(stage.lib, stage.source, stage.config, stage.output)
    assert counts["out_of_day_submissions"] == 1
    with closing(sqlite3.connect(stage.output)) as db:
        payload = json.loads(db.execute("SELECT payload FROM bot_board_snapshots").fetchone()[0])
        assert [entry["problem_id"] for entry in payload["submissions"]] == ["", "", "0"]


async def test_nested_snapshots_cannot_disappear_into_an_empty_mapping(stage):
    stage.plan["boards"] = {}
    write(stage.config, stage.plan)
    folder = stage.lib / "Peeper-Board-Generator/data"
    path = folder / f"school_1-{DAY}.json"
    (folder / "unexpected").mkdir()
    path.rename(folder / "unexpected" / path.name)
    with pytest.raises(Conflict, match="平铺"):
        rehearse(stage.lib, stage.source, stage.config, stage.output)
    assert not stage.output.exists()
