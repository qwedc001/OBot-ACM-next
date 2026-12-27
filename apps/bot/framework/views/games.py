"""Presentation models for the two turn-based game cards."""

from .takumi import TakumiBackend, view


class CodeBackend(TakumiBackend):
    def pages(self, renderer, model):
        history = model["history"]
        body = view(
            "games/code.html",
            **model,
            first=model["trials"] - len(history) + 1,
            digits=model["answer"] or "?" * model["length"],
        )
        yield renderer.card(
            body,
            title="1A2B 猜数字",
            stylesheet="games/code.css",
            tips="A 表示数字和位置都正确，B 表示数字正确、位置不同。",
        )


class GardenBackend(TakumiBackend):
    def pages(self, renderer, model):
        columns = len(model["field"][0])
        body = view("games/garden.html", **model, columns=columns)
        yield renderer.card(
            body,
            title="方块花圃",
            stylesheet="games/garden.css",
            tips="顺时针旋转后在指定列最低处种植，凑满 2×2 即可收获。",
        )
