"""Nowcoder ACM profiles, including teams; no per-member or history fanout."""

import asyncio
import json
from dataclasses import replace
from time import time

from ..profiles import Profile, ProfileNotFound, ProfileSection, clean, number
from ._contests import nowcoder_contests
from ._profiles import ProfileClient, content, document, elements, optional
from .http import UpstreamError


class NowcoderClient(ProfileClient):
    pattern = r"[1-9][0-9]{0,19}"
    hint = "牛客暂不支持昵称检索，请使用数字 UID，例如 /nk user 123456。"

    async def contests(self):
        async def category(identifier, label):
            response = await self.http.request(
                "GET",
                "https://ac.nowcoder.com/acm/contest/vip-index",
                params={"topCategoryFilter": identifier},
            )
            return await asyncio.to_thread(nowcoder_contests, response.text, label)

        groups = await asyncio.gather(category(13, "牛客系列赛"), category(14, "高校比赛"))
        return tuple({c.key: c for group in groups for c in group}.values())

    async def find_contest(self, name: str) -> str | None:
        """Search both legacy categories, including contests outside the recent list."""

        async def search(category):
            response = await self.http.request(
                "GET",
                "https://ac.nowcoder.com/acm-heavy/acm/contest/search-detail",
                params={"searchName": name, "topCategoryFilter": category},
            )
            return await asyncio.to_thread(self._search_rows, response.text)

        groups = await asyncio.gather(search(13), search(14))
        candidates = {key: start for group in groups for key, start in group}
        if not candidates:
            return None
        if name.strip() in candidates:
            return name.strip()
        now = time()
        # Prefer the most recent started contest; otherwise the nearest future one.
        return min(candidates, key=lambda key: (candidates[key] > now, abs(now - candidates[key]), key))

    @staticmethod
    def _search_rows(html):
        root = document(html)
        rows = root.xpath("//tr[contains(concat(' ', normalize-space(@class), ' '), ' js-item ')]")
        if not rows and (not root.xpath("//table") or root.xpath("//table//tr[td]")):
            raise UpstreamError("Nowcoder: unexpected contest search page")
        candidates = []
        try:
            for row in rows:
                data = json.loads(row.get("data-json"))
                cid = str(data["contestId"])
                if not cid.isascii() or not cid.isdecimal() or cid.startswith("0") or len(cid) > 12:
                    raise ValueError
                candidates.append((cid, int(data["contestStartTime"]) / 1000))
        except (TypeError, ValueError, OverflowError, KeyError):
            raise UpstreamError("Nowcoder: invalid contest search result") from None
        return candidates

    async def _fetch(self, handle: str) -> Profile:
        profile = await self._basic(handle)
        history, teams, members = await asyncio.gather(
            optional(lambda: self._history(handle)),
            optional(lambda: self._teams(handle)),
            optional(lambda: self._members(handle)) if profile.is_team else asyncio.sleep(0, result=()),
        )
        sections, warnings, metrics = [], [], list(profile.metrics)
        if history is not None:
            count, recent = history
            if count is not None:
                metrics.insert(1, ("Rated 比赛数", str(count)))
            sections.append(recent)
        else:
            warnings.append("最近比赛暂时无法获取。")
        for title, lines in (("加入的队伍", teams), ("队伍成员", members)):
            if lines is None:
                warnings.append(title + "暂时无法获取。")
            elif lines:
                sections.append(ProfileSection(title, tuple(lines)))
        return replace(profile, metrics=tuple(metrics), sections=tuple(sections), warnings=tuple(warnings))

    async def standings(self, contest_id: int | str, search_user_name: str = "") -> dict:
        """Fetch real-time standings for a contest, optionally filtered by user handle."""
        cid = str(contest_id).strip()
        params = {"id": cid, "limit": 0}
        if search_user_name:
            params["searchUserName"] = search_user_name.strip()

        first = await self._rank_page(params)
        info = first.get("basicInfo", {})
        pages = info.get("pageCount", 1)
        if type(pages) is not int or pages < 0 or (pages == 0 and first["rankData"]):
            raise UpstreamError("Nowcoder: invalid page count")

        # The chat shows ten rows and tells users if more exist. Follow the
        # advertised pages even when a filtered intermediate page is empty.
        rows = list(first["rankData"])
        seen = [rows.copy()]
        for page in range(2, pages + 1):
            if len(rows) > 10:
                break
            if page > 20:
                raise UpstreamError("Nowcoder: standings page limit reached")
            current = await self._rank_page({**params, "page": page})
            batch = current["rankData"]
            if batch and batch in seen:
                raise UpstreamError("Nowcoder: repeated standings page")
            seen.append(batch)
            rows.extend(batch)

        return {
            "contest_id": cid,
            "basic_info": info,
            "rank_type": info.get("rankType", "ICPC"),
            "rank_data": rows,
            "problem_data": first.get("problemData", []),
        }

    async def _rank_page(self, params: dict) -> dict:
        data = await self.http.get_json(
            "https://ac.nowcoder.com/acm-heavy/acm/contest/real-time-rank-data",
            params=params,
        )
        if not isinstance(data, dict):
            raise UpstreamError("Nowcoder: invalid standings API response")
        if data.get("msg") != "OK":
            raise UpstreamError("Nowcoder API error: FAIL")
        page = data.get("data")
        if not isinstance(page, dict):
            raise UpstreamError("Nowcoder: missing data field in standings response")
        rows = page.get("rankData")
        if not isinstance(rows, list) or any(not isinstance(entry, dict) for entry in rows):
            raise UpstreamError("Nowcoder: invalid rankData entries")
        info = page.get("basicInfo", {})
        if not isinstance(info, dict) or str(info.get("contestId", params["id"])) != params["id"]:
            raise UpstreamError("Nowcoder: invalid standings metadata")
        return page

    @staticmethod
    def format_standing_entry(standing: dict, rank_type: str = "ICPC") -> str:
        """Format a single standing record into readable text."""
        ranking = clean(standing.get("ranking", "?"), 12)
        user_name = clean(standing.get("userName", "未知"), 64)
        school = clean(standing.get("school", ""), 64)
        school_str = f" @{school}" if school else ""
        is_team = bool(standing.get("team"))
        participate_type = "团队" if is_team else "个人"
        ac_count = clean(standing.get("acceptedCount", 0), 12)

        if rank_type == "ICPC":
            penalty_ms = standing.get("penaltyTime", 0)
            try:
                penalty_min = int(penalty_ms or 0) // 60000
            except (ValueError, TypeError):
                penalty_min = 0
            score_info = f"罚时 {penalty_min}"
        else:
            total_score = clean(standing.get("totalScore", 0), 20)
            score_info = f"总分 {total_score}"

        return f"#{ranking} {user_name}{school_str}\n{participate_type}，通过 {ac_count} 题，{score_info}"

    async def _basic(self, handle):
        response = await self.http.request(
            "GET",
            f"https://ac.nowcoder.com/acm/contest/profile/{handle}",
            accepted_statuses=frozenset({404}),
        )
        if response.status_code == 404:
            raise ProfileNotFound
        # Explicit UTF-8: this site's HTML has a charset meta tag but its HTTP
        # Content-Type may omit charset; httpx's default is suitable here.
        return await asyncio.to_thread(self.parse, response.text, handle)

    async def _page(self, path, **params):
        data = await self.http.get_json("https://ac.nowcoder.com/" + path, params=params)
        if (
            not isinstance(data, dict)
            or data.get("msg") != "OK"
            or not isinstance(data.get("data"), dict)
            or not isinstance(data["data"].get("dataList"), list)
            or not isinstance(data["data"].get("pageInfo", {}), dict)
            or any(not isinstance(row, dict) for row in data["data"]["dataList"])
        ):
            raise UpstreamError("Nowcoder: invalid profile API response")
        return data["data"]["dataList"], data["data"].get("pageInfo", {})

    async def _history(self, handle):
        rows, page = await self._page(
            "acm-heavy/acm/contest/profile/contest-joined-history",
            uid=handle,
            onlyJoinedFilter="true",
            onlyRatingFilter="true",
            contestEndFilter="true",
        )
        total = page.get("totalCount")
        count = total if type(total) is int else (len(rows) if page.get("pageCount") == 1 else None)
        if not rows:
            return count, ProfileSection("最近比赛", ("还未参加过 Rated 比赛",))
        last = rows[0]
        return count, ProfileSection(
            "最近比赛",
            (
                clean(last["contestName"]),
                f"位次 {last['rank']} · AC 数量 {last['acceptedCount']} · Rating {int(last['changeValue']):+d}",
            ),
        )

    async def _teams(self, handle):
        rows, _ = await self._page("acm/contest/profile/user-team-list", uid=handle)
        return tuple(f"{clean(row['name'], 80)} · Rating {int(row['rating'])}" for row in rows[:5])

    async def _members(self, handle):
        rows, _ = await self._page("acm/team/member-list", teamId=handle)

        async def member_line(row):
            text = clean(row["name"], 80) + (" · 队长" if row.get("isTeamAdmin") else "")
            uid = str(row.get("uid", ""))
            if not uid.isdigit():
                return text
            profile = await optional(lambda: self._basic(uid))
            if profile is not None:
                text += f" · Rating {profile.rating if profile.rating is not None else 'Unrated'}"
            return text

        return tuple(await asyncio.gather(*(member_line(row) for row in rows[:5])))

    @staticmethod
    def parse(source: str, handle: str) -> Profile:
        tree = document(source)
        name = content(elements(tree, "coder-name"))
        if not name:
            if elements(tree, "null"):
                raise ProfileNotFound
            raise UpstreamError("Nowcoder: unrecognized profile page")
        boxes = elements(tree, "profile-status-box")
        if not boxes:
            raise UpstreamError("Nowcoder: profile status missing")
        box = boxes[0]
        ratings = box.xpath(".//*[contains(concat(' ',normalize-space(@class),' '),' state-num ')]")
        rating = number(content(ratings))
        if rating is None:
            raise UpstreamError("Nowcoder: invalid rating")
        metrics = tuple(
            (label, content(nodes))
            for suffix, label in (("/rating-index", "位次"), ("/following", "关注"), ("/followers", "粉丝"))
            if (nodes := box.xpath(f".//a[contains(@href,'{suffix}')]"))
        )
        team = bool(elements(tree, "group-member-btn"))
        details = tuple(
            value
            for value in (
                content(elements(tree, "coder-brief")),
                *(clean(node.text_content()) for node in elements(tree, "coder-edu-txt")),
            )
            if value
        )
        return Profile(
            "牛客",
            clean(name, 64),
            f"https://ac.nowcoder.com/acm/contest/profile/{handle}",
            rating,
            "团队" if team else "ACM",
            metrics,
            details[:6],
            avatar_url=next(iter(tree.xpath("//a[contains(@class,'head-pic')]//img/@src")), None),
            timeline=(f"UID {handle}",) + (("团队账号",) if team else ()),
            is_team=team,
        )
