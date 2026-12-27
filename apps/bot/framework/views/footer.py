"""Shared information area for every generated OBot image.

Drawing imports stay inside the render worker. Content is application metadata,
never deployment URLs, user identifiers, timestamps or runtime configuration.
"""

from framework import __version__

PROJECT_URL = "https://github.com/qwedc001/OBot-ACM-next"
COPYRIGHT = "© OBot-Next-Dev-Team"


class CardFooter:
    """Public metadata used by the shared three-line footer template."""

    @staticmethod
    def lines(detail: str = "", *, page: int = 1, total: int = 1) -> tuple[str, ...]:
        if total > 1:
            detail = f"{detail} · 第 {page}/{total} 页"
        return (
            f"OBot's Next ACM Bot · v{__version__}",
            PROJECT_URL,
            COPYRIGHT + (" · " + detail if detail else ""),
        )
