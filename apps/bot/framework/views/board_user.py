"""Public training statistics use the same isolated card as other profiles."""

from .gradients import Gradient
from .profile import STYLE
from .sections import icon
from .takumi import TakumiBackend, view


class BoardUserBackend(TakumiBackend):
    def pages(self, renderer, model):
        accent = "#167A76"
        body = view(
            "profile/board_user.html",
            symbol=icon("Contest", 36),
            uid=model["uid"],
            name=model["name"],
            metrics=model["metrics"],
            size=renderer.fit_size([value for _, value in model["metrics"]], 300, 56, 40),
        )
        yield renderer.card(
            body, width=1472, gradient=Gradient(accent, ("#FCFCFC", accent)), stylesheet=STYLE
        )
