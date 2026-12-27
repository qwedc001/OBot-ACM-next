"""Offline migration rehearsal. No bot startup, network, in-place writes or new access grants."""

import argparse
import json
import os
import re
import sqlite3
import tempfile
import time
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import uuid4

from .curation.contestlist.store import ContestStore
from .curation.errors import StoreError
from .curation.pickone import chat
from .curation.pickone.hashing import ThumbnailError, make_thumbnail
from .curation.pickone.store import PickOneStore


class Conflict(ValueError):
    """Only describe the record position and conflict. Never echo identities or payloads."""


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Conflict("JSON 包含重复键")
    return obj


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)


def _players(db, records, users, counts):
    if records.keys() != users.keys():
        raise Conflict(
            f"CF 身份映射缺项 {len(records.keys() - users.keys())}，多余 {len(users.keys() - records.keys())}"
        )
    seen = set()
    for index, (key, player) in enumerate(records.items(), 1):
        label = f"CF 第 {index} 条"
        owner = db.execute("SELECT user_id FROM bot_identities WHERE key=?", (users[key],)).fetchone()
        if not owner or owner[0] in seen:
            raise Conflict(f"{label} 缺少唯一的已核实身份")
        uid = owner[0]
        seen.add(uid)
        status, ptt, history = player["bind_status"], player["ptt"], player["contest_history"]
        if (
            type(status) is not int
            or status not in (0, 1, 2)
            or type(ptt) is not int
            or not isinstance(history, list)
            or any(type(score) is not int for score in history)
            or (history[-1] if history else 0) != ptt
        ):
            raise Conflict(f"{label} 状态或绝对积分历史异常")
        handle = player["handle"] if status == 2 else None
        if status == 2 and (not isinstance(handle, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", handle)):
            raise Conflict(f"{label} 账号无效")
        binding = db.execute(
            "SELECT user_id,handle,status FROM bot_cf_bindings WHERE user_id=? OR handle=? COLLATE NOCASE",
            (uid, handle),
        ).fetchall()
        saved = db.execute(
            "SELECT ptt,contest_history FROM bot_cf_user_ptt WHERE user_id=?", (uid,)
        ).fetchone()
        if db.execute(
            "SELECT 1 FROM bot_cf_pending_bindings WHERE user_id=? OR handle=? COLLATE NOCASE", (uid, handle)
        ).fetchone():
            raise Conflict(f"{label} 已有待确认绑定")
        if binding or saved:
            expected = [(uid, handle, "bound")] if handle else []
            if not saved or (saved[0], json.loads(saved[1])) != (ptt, history) or binding != expected:
                raise Conflict(f"{label} 绑定或积分冲突")
            counts["reused_players"] += 1
        else:
            if (
                handle
                and db.execute(
                    "SELECT 1 FROM bot_cf_binding_logs WHERE user_id=? OR handle=? COLLATE NOCASE",
                    (uid, handle),
                ).fetchone()
            ):
                raise Conflict(f"{label} 新版已存在绑定历史，请人工核对")
            now = time.time()
            if handle:
                created = int(player["establish_binding_time"]) or now
                db.execute(
                    "INSERT INTO bot_cf_bindings(user_id,handle,status,created_at,updated_at) VALUES(?,?,'bound',?,?)",
                    (uid, handle, created, now),
                )
                db.execute(
                    "INSERT INTO bot_cf_binding_logs(user_id,handle,action,detail,created_at) VALUES(?,?,'bind','legacy',?)",
                    (uid, handle, now),
                )
            db.execute(
                "INSERT INTO bot_cf_user_ptt(user_id,ptt,contest_history,created_at,updated_at) VALUES(?,?,?,?,?)",
                (uid, ptt, json.dumps(history), now, now),
            )
        counts["players"] += 1
        counts["bindings"] += int(status == 2)
        counts["pending_skipped"] += int(status == 1)
        counts["history"] += len(history)


def _user(row):
    # Older rank rows were flat. Never carry mail, QQ, avatar URLs or arbitrary fields forward.
    user = row.get("user", row)
    uid = str(user["uid"])
    name = user["name"] if "user" in row else user["user_name"]
    if not re.fullmatch(r"-?\d{1,16}", uid) or not isinstance(name, str) or len(name) > 96:
        raise Conflict("榜单用户格式异常")
    return {"uid": uid, "name": name, "register_at": int(user.get("register_at", 0))}


def _daily(raw):
    if not all(isinstance(raw[k], list) for k in ("submissions", "rankings")):
        raise Conflict("榜单缺少有效的提交或排名列表")
    if any(not isinstance(item[k], str) for item in raw["submissions"] for k in ("problem_name", "verdict")):
        raise Conflict("榜单提交格式异常")
    if len(raw["rankings"]) > 5000 or len(raw["submissions"]) > 20000:
        raise Conflict("榜单记录超过新版上限")
    return {
        "rankings": [
            {
                "user": _user(r),
                "rank": str(int(r["rank"])),
                "accepted": str(int(str(r["accepted"]).replace(",", ""))),
                "unrated": False,
            }
            for r in raw["rankings"]
        ],
        "submissions": [
            {
                "user": _user(s),
                "at": int(s["at"]),
                "verdict": s["verdict"],
                "score": float(s["score"]),
                "problem_id": str(s.get("problem_id", "")),
                "problem_name": s["problem_name"],
            }
            for s in raw["submissions"]
        ],
    }


def _snapshots(db, directory, boards, counts):
    mapped, seen = set(), set()
    for index, targets in enumerate(boards.values(), 1):
        if not isinstance(targets, list) or not targets:
            raise Conflict(f"榜单映射第 {index} 项没有目标")
        for target in targets:
            config = target["id"]
            row = db.execute(
                "SELECT scope,host,revision FROM bot_board_configs WHERE id=?", (config,)
            ).fetchone()
            if config in mapped or row != (target["scope"], target["host"], target["revision"]):
                raise Conflict(f"榜单映射第 {index} 项重复或与确认后的配置不一致")
            mapped.add(config)
    for index, file in enumerate(sorted(directory.glob("*.json")), 1):
        prefix, day = file.stem[:-11], file.stem[-10:]
        try:
            valid_day = file.stem[-11:-10] == "-" and date.fromisoformat(day).isoformat() == day
        except ValueError:
            valid_day = False
        if prefix not in boards or not valid_day:
            raise Conflict(f"第 {index} 份快照日期无效或没有归属")
        seen.add(prefix)
        payload = _daily(_read(file))
        encoded = json.dumps(payload, allow_nan=False)
        counts["source_days"] += 1
        for target in boards[prefix]:
            key = target["id"], day
            old = db.execute(
                "SELECT revision,payload FROM bot_board_snapshots WHERE config_id=? AND day=?", key
            ).fetchone()
            if old:
                if old[0] != target["revision"] or json.loads(old[1]) != payload:
                    raise Conflict(f"第 {index} 份快照与已有数据冲突")
                counts["reused_snapshots"] += 1
            else:
                db.execute(
                    "INSERT INTO bot_board_snapshots(id,config_id,day,revision,captured_at,payload) VALUES(?,?,?,?,?,?)",
                    (uuid4().hex, *key, target["revision"], file.stat().st_mtime, encoded),
                )
            counts["snapshots"] += 1
    if seen != boards.keys():
        raise Conflict(f"{len(boards.keys() - seen)} 个榜单映射没有对应快照")


def _curation(lib, counts):
    # Run the application's readers against the staged original bytes.
    contests = ContestStore(lib / "Contest-List-Renderer" / "manual_contests.json").summary()
    if not contests["file_available"] or contests["invalid"] or contests["duplicates"]:
        raise Conflict(f"手动比赛缺失或异常，无效 {contests['invalid']}，重复 {contests['duplicates']}")
    counts["contests"] = contests["total"]
    gallery = PickOneStore(lib / "Pick-One")
    categories = gallery.load_categories()
    if not gallery.config_path.is_file() or len(categories) != len(gallery.load_raw_config()):
        raise Conflict("图库配置缺失或分类格式异常")
    counts["categories"] = len(categories)
    counts["audit"] = gallery.audit_count()
    for info in gallery.check_integrity()["categories"]:
        if info["parser_without_image"]:
            raise Conflict(f"图库有 {info['parser_without_image']} 条描述找不到图片")
        counts["missing_metadata"] += info["image_without_parser"]
        for entry in gallery.iter_image_stats(info["img_key"]):
            counts["images"] += 1
            counts["descriptions"] += bool(entry.ocr_text)
            counts["likes"] += entry.likes
            counts["comments"] += len(entry.comments)
            counts["pickups"] += entry.pickup_times
    files = list(gallery.lib_dir.rglob("*.gif"))
    if len(files) != counts["images"] + counts["audit"]:
        raise Conflict("图库有未识别或无法归属的图片")
    for index, file in enumerate(sorted(files), 1):
        try:
            # Legacy attachments kept their original bytes under a common .gif suffix.
            with file.open("rb") as stream:
                raw = stream.read(chat.MAX_IMAGE_BYTES + 1)
            if len(raw) > chat.MAX_IMAGE_BYTES:
                raise ThumbnailError("oversized")
            make_thumbnail(raw)
        except (OSError, ValueError, ThumbnailError):
            raise Conflict(f"图库第 {index} 份媒体超限或无法读取") from None


def rehearse(lib: Path, database: Path, mapping: Path, output: Path | None = None) -> dict[str, int]:
    """Read a stopped SQLite copy. Publish a separate candidate only after every check passes."""
    plan, counts = _read(mapping), Counter()
    if any(path.is_symlink() for path in lib.rglob("*")):
        raise Conflict("演练目录含符号链接，请使用独立文件副本")
    _curation(lib, counts)
    with tempfile.TemporaryDirectory(dir=output.parent if output else None) as folder:
        candidate = Path(folder) / "candidate.sqlite3"
        candidate.touch(mode=0o600)
        with closing(sqlite3.connect(candidate)) as db:
            with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as source:
                source.backup(db)
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                _players(db, _read(lib / "Duel" / "codeforces.json"), plan["users"], counts)
                _snapshots(db, lib / "Peeper-Board-Generator" / "data", plan["boards"], counts)
                if db.execute("PRAGMA foreign_key_check").fetchone() or db.execute(
                    "PRAGMA integrity_check"
                ).fetchone() != ("ok",):
                    raise Conflict("数据库一致性检查失败")
        if output:
            os.link(candidate, output)  # Never replace an existing file, even in a race.
    return dict(counts)


def main():
    parser = argparse.ArgumentParser(description="离线核对旧版数据，默认只演练")
    for arg in ("lib", "database", "mapping"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--output", type=Path, help="可选，另存到不存在的 SQLite 文件")
    args = parser.parse_args()
    try:
        print(json.dumps(rehearse(**vars(args)), sort_keys=True))
    except Conflict as exc:
        parser.error(str(exc))
    except FileExistsError:
        parser.error("输出已存在，拒绝覆盖")
    except (
        OSError,
        sqlite3.Error,
        StoreError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
    ):
        parser.error("读取或校验失败，请检查文件、映射、数据格式及 SQLite 版本")


if __name__ == "__main__":
    main()
