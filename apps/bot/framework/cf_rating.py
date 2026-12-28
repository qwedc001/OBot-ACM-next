"""Bounded single-user CF estimates, following OBot-ACM's Carrot/TLE rating method.

The public rating changes already carry each rated contestant's rank. During a
live round use the official individual standings and pre-round ratings instead.
The expensive work runs in a worker thread, with one field cached per contest.
"""

from collections import Counter
from dataclasses import dataclass
from functools import cache
from math import sqrt

MAX_PLAYERS = 25_000
LOW, HIGH = -500, 6000


@dataclass(frozen=True)
class Player:
    handle: str
    rank: int
    rating: int
    change: int | None = None


def _last(low, high, accept):
    while high - low > 1:
        mid = (low + high) // 2
        if accept(mid):
            low = mid
        else:
            high = mid
    return low


class RatingField:
    @classmethod
    def finished(cls, contest_id, changes):
        if not isinstance(changes, list) or not 2 <= len(changes) <= MAX_PLAYERS:
            return None
        players = []
        for row in changes:
            old = row["oldRating"]
            # Since round 1360, unrated entrants get a virtual initial 1400.
            rating = 1400 if contest_id >= 1360 and old == 0 else old
            players.append(Player(row["handle"].casefold(), row["rank"], rating, row["newRating"] - old))
        return cls(players)

    @classmethod
    def live(cls, contest, rows, rated):
        if not isinstance(rows, list) or not 2 <= len(rows) <= MAX_PLAYERS:
            return None
        if not isinstance(rated, list) or not 1 <= len(rated) <= MAX_PLAYERS:
            return None
        ratings = {user["handle"].casefold(): user["rating"] for user in rated}
        educational = "educational" in contest["name"].casefold()
        players = []
        for row in rows:
            party = row["party"]
            if "teamId" in party or len(party["members"]) != 1:
                return None
            handle = party["members"][0]["handle"].casefold()
            rating = ratings.get(handle, 1400)
            if educational and rating >= 2100:
                continue
            players.append(Player(handle, row["rank"], rating))
        if len(players) < 2 or not any(p.handle in ratings for p in players):
            return None
        return cls(players)

    def __init__(self, players):
        self.players = {p.handle: p for p in players}
        if len(self.players) != len(players) or any(
            type(p.rating) is not int or not LOW <= p.rating < HIGH or type(p.rank) is not int or p.rank < 1
            for p in players
        ):
            raise ValueError("Invalid rating field")
        # Assign the last position in each tie, excluding unrated participants.
        ordered = sorted(players, key=lambda p: p.rank)
        self.positions = {p.rank: index for index, p in enumerate(ordered, 1)}
        counts = Counter(p.rating for p in players)
        span = HIGH - LOW
        chances = [1 / (1 + 10 ** (diff / 400)) for diff in range(-span, span + 1)]

        @cache
        def seed(rating):
            return 1 + sum(n * chances[span + rating - other] for other, n in counts.items())

        self.chances = chances
        self.seed = seed
        deltas = [self._delta(player, player.rating) for player in sorted(ordered, key=lambda p: -p.rating)]
        n = len(players)
        correction = int(-sum(deltas) / n) - 1
        top = min(4 * round(sqrt(n)), n)
        shift = int(-(sum(deltas[:top]) + top * correction) / top)
        self.adjustment = correction + max(-10, min(0, shift))

    def _delta(self, player, rating):
        def expected(value):
            return self.seed(value) - self.chances[HIGH - LOW + value - player.rating]

        target = sqrt(self.positions[player.rank] * expected(rating))
        need = _last(2, HIGH, lambda n: expected(n) >= target) - 1
        return int((need - rating) / 2)

    def describe(self, handle):
        player = self.players.get(handle.casefold())
        if player is None:
            return "未计入本场 Rating。"
        performance = (
            "∞"
            if self.positions[player.rank] == 1
            else _last(LOW, HIGH, lambda rating: self._delta(player, rating) + self.adjustment > 0)
        )
        if player.change is None:
            change = f"Rating 预测变化 {self._delta(player, player.rating) + self.adjustment:+d}"
        else:
            change = f"Rating 实际变化 {player.change:+d}"
        return f"表现分估计 {performance}，{change}"
