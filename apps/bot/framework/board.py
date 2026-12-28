"""Board domain inputs shared by the client, service, web and plugin."""

import re
from dataclasses import dataclass
from datetime import datetime
from unicodedata import normalize
from urllib.parse import urlsplit, urlunsplit


class BoardError(Exception):
    pass


# Unicode Default_Ignorable_Code_Point. Text-only deployments do not require
# the optional rendering packages.
_IGNORABLE = re.compile(
    r"[\u00ad\u034f\u061c\u115f-\u1160\u17b4-\u17b5\u180b-\u180f\u200b-\u200f"
    r"\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8"
    r"\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff]"
)


def visible_name(value: str) -> str:
    return " ".join(normalize("NFC", _IGNORABLE.sub("", value)).split())


def user_uid(data, kind, value) -> str | None:
    if kind == "name":
        query = visible_name(value)
        if not query:
            return None
        if "…" in query or re.search(r"\(UID [^)]+\)\**$", query):
            raise BoardError("名称带有省略号或 UID 标记，请使用 UID 查询。")
        matches = {
            str(row["user"]["uid"])
            for rows in (data["rankings"], data["submissions"])
            for row in rows
            if visible_name(row["user"]["name"]) == query
        }
        if len(matches) > 1:
            raise BoardError("名称匹配到多个用户，请使用 UID 查询。")
        if not matches:
            return None
        value = matches.pop()
    elif kind != "id":
        raise BoardError("用法：/board user id 用户ID 或 /board user name 用户名。")
    if not re.fullmatch(r"[0-9]{1,9}", str(value)) or not int(value):
        raise BoardError("用户 ID 应为不超过 9 位的正整数。")
    return str(int(value))


@dataclass(frozen=True)
class BoardUser:
    """The entire projection available to shared conversations."""

    name: str
    uid: str
    submissions: int
    accepted: int
    average: float

    @classmethod
    def lookup(cls, data, value, uid, *, show_unrated):
        if not show_unrated:
            visible = {str(row["user"]["uid"]) for row in data["rankings"] if not row["unrated"]}
            data = {
                key: [row for row in data[key] if str(row["user"]["uid"]) in visible]
                for key in ("rankings", "submissions")
            }
        if uid is None:
            uid = user_uid(data, "name", value)
        if uid is None:
            return None
        rows = [row for row in data["submissions"] if str(row["user"]["uid"]) == uid]
        user = next(
            (row["user"] for row in data["rankings"] if str(row["user"]["uid"]) == uid),
            rows[0]["user"] if rows else None,
        )
        if user is None:
            return None
        return cls(
            visible_name(user["name"]),
            uid,
            len(rows),
            sum(row["verdict"] == "Accepted" for row in rows),
            sum(row["score"] for row in rows) / len(rows) if rows else 0,
        )

    def statistics(self):
        if not self.submissions:
            return "今日暂无提交。"
        return (
            f"今日提交：{self.submissions} 次\n平均分：{self.average:.2f}"
            f"\nAC率：{self.accepted / self.submissions:.2%}"
        )

    def text(self):
        return f"用户 {self.name} (UID {self.uid})\n\n{self.statistics()}"


def board_name(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[\w-]{1,32}", value):
        raise BoardError("配置名称请使用 1～32 个字母、数字、汉字、下划线或短横线。")
    return value.casefold()


def hydro_host(value: str) -> str:
    if not isinstance(value, str) or len(value) > 512:
        raise BoardError("请填写有效的 HydroOJ HTTPS 地址。")
    try:
        parts = urlsplit(value.strip())
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or parts.port not in (None, 443)
            or not re.fullmatch(r"(?:/d/[\w-]+)?/?", parts.path)
        ):
            raise ValueError
        hostname = parts.hostname.encode("idna").decode("ascii")
        if ":" in hostname:
            hostname = f"[{hostname}]"
        return urlunsplit(("https", hostname, parts.path.rstrip("/") + "/", "", ""))
    except (ValueError, UnicodeError):
        raise BoardError(
            "请使用公网 HTTPS 地址，可包含 /d/域名 路径，不要包含账号、参数或其他路径。"
        ) from None


def day_string(value: str) -> str:
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
        if parsed != value:
            raise ValueError
        return parsed
    except ValueError:
        raise BoardError("日期格式应为 YYYY-MM-DD。") from None
