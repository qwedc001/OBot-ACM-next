"""Image limits and contiguous column balancing."""

from ..rendering.limits import MAX_EDGE, MAX_PIXELS, fits

__all__ = ["MAX_EDGE", "MAX_PIXELS", "CardLayout", "fits", "split_columns"]


class CardLayout:
    """Ocean's dimensions, shared by the measured columns and the template."""

    margin = 32
    side = 96
    column = 916
    column_gap = 192
    section_gap = 108

    @classmethod
    def width(cls, count):
        return 2 * (cls.margin + cls.side) + count * cls.column + (count - 1) * cls.column_gap


def split_columns(items, count, height, gap=0):
    """Find the shortest possible tallest column, keeping consecutive sections together."""
    if not items:
        return []
    heights = [height(item) for item in items]

    def partition(limit):
        columns = [[]]
        used = 0
        for item, size in zip(items, heights, strict=True):
            if columns[-1] and used + gap + size > limit:
                columns.append([])
                used = 0
            used += size + (gap if columns[-1] else 0)
            columns[-1].append(item)
        return columns

    low, high = max(heights), sum(heights) + (len(items) - 1) * gap
    while low < high:
        middle = (low + high) // 2
        if len(partition(middle)) <= max(1, count):
            high = middle
        else:
            low = middle + 1
    return partition(low)
