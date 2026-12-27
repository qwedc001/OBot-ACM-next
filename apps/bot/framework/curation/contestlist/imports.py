"""Strict create-only submissions from chat, sharing the Dashboard review queue."""

import re
from datetime import datetime

from ...contests import TIMEZONE
from ..errors import ValidationError
from ..repository import OPEN_STATUSES, STATUS_CONFLICT
from .changes import SLUG
from .hashing import hash_of
from .store import clean_fields
from .types import TYPE_CREATE


def submit_manual(repo, store, actor, platform, abbr, name, start, duration, supplement):
    if not re.fullmatch(r"(?:[0-9]{12}|[0-9]{14})", start):
        raise ValidationError("时间请用北京时间 YYMMDDhhmmss 或 YYYYMMDDhhmmss。")
    try:
        stamp = datetime.strptime("20" + start if len(start) == 12 else start, "%Y%m%d%H%M%S")
    except ValueError:
        raise ValidationError("开始日期或时间无效，请检查年月日和时分秒。") from None
    if not re.fullmatch(r"[0-9]{1,6}", duration):
        raise ValidationError("时长须为 60–604800 之间的整数秒。")
    fields = clean_fields(
        {
            "platform": platform,
            "abbr": abbr,
            "name": name,
            "start_time": int(stamp.replace(tzinfo=TIMEZONE).timestamp()),
            "duration": int(duration),
            "supplement": supplement,
        }
    )
    if store.conflicts_with(fields) is not None:
        raise ValidationError("同一比赛已存在，如需修改请在工作台提交。")
    key = hash_of(fields)
    _, count = repo.list_submissions(
        plugin=SLUG, img_key=key, statuses=(*OPEN_STATUSES, STATUS_CONFLICT), limit=1
    )
    if count:
        raise ValidationError("同一比赛已有在途提交，请在工作台查看进度。")
    submission, _ = repo.upsert_submission(
        plugin=SLUG,
        type=TYPE_CREATE,
        img_key=key,
        target="",
        submitted_value=fields,
        note="从聊天导入",
        author_id=actor.id,
    )
    repo.add_log(
        actor_id=actor.id,
        username=actor.id,
        action="submit_contest",
        detail=f"create {TYPE_CREATE} @ {key}",
        is_admin=True,
    )
    return submission.id
