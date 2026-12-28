"""Presentation models for the two turn-based game cards."""

from ..games.garden import SHAPES, rotate
from .gradients import Gradient
from .takumi import TakumiBackend, view

NIGHT = Gradient("Guess-1A2B", ("#1e1b4b", "#4c1d95", "#0f172a"))
GARDEN = Gradient("方块花圃", ("#343434", "#343434"))


class CodeBackend(TakumiBackend):
    def pages(self, renderer, model):
        history, answer = model["history"], model["answer"]
        won = bool(answer and history and history[-1][0] == answer)
        body = view(
            "games/code.html",
            **model,
            first=model["trials"] - len(history) + 1,
            won=won,
        )
        yield renderer.card(body, dark=True, gradient=NIGHT, stylesheet="games/code.css", detail=NIGHT.name)


class GardenBackend(TakumiBackend):
    def pages(self, renderer, model):
        field, piece = model["field"], model["piece"]
        rotations = []
        if piece:
            color = next((i for i, (_, shape) in enumerate(SHAPES, 1) if shape == piece), 1)
            for turns in range(4):
                shape = rotate(piece, turns)
                rotations.append([[color if cell == "#" else 0 for cell in row] for row in shape])
        body = view("games/garden.html", **model, columns=len(field[0]), rotations=rotations)
        yield renderer.card(
            body, dark=True, gradient=GARDEN, stylesheet="games/garden.css", detail=GARDEN.name
        )
