"""Put OCR lines into reading order, so that sentences which wrap over several lines stay whole."""

from __future__ import annotations

import re

from .ocr import Line
from .parse import clean, straighten, turn

_HEADING = re.compile(r"\b[il1]ngred", re.I)


def _left(line: Line) -> float:
    return line.cx - line.width / 2


def _right(line: Line) -> float:
    return line.cx + line.width / 2


def _join_rows(lines: list[Line]) -> list[Line]:
    """Join pieces of one printed line that OCR returned separately."""
    rows: list[Line] = []
    for line in sorted(lines, key=_left):
        for i, row in enumerate(rows):
            size = min(row.height, line.height)
            gap = _left(line) - _right(row)
            if abs(row.cy - line.cy) < 0.4 * size and -size < gap < 1.2 * size:
                left, right = _left(row), max(_right(row), _right(line))
                rows[i] = Line(
                    f"{row.text} {line.text}", (left + right) / 2, line.cy, right - left,
                    max(row.height, line.height), 0.0, min(row.score, line.score),
                )  # fmt: skip
                break
        else:
            rows.append(line)
    return rows


def blocks(lines: list[Line]) -> list[list[Line]]:
    """Group lines into paragraphs: each line is followed by the nearest one below that lines up with it."""
    rest = sorted(_join_rows(lines), key=lambda l: l.cy)
    result = []
    while rest:
        block = [rest.pop(0)]
        while True:
            last = block[-1]
            below = [
                l
                for l in rest
                if 0.3 * last.height < l.cy - last.cy < 2.2 * max(last.height, l.height)
                and 0.5 < l.height / last.height < 2
                and min(_right(l), _right(last)) - max(_left(l), _left(last)) > 0.5 * min(l.width, last.width)
            ]
            if not below:
                break
            following = min(below, key=lambda l: l.cy - last.cy + 0.3 * abs(_left(l) - _left(last)))
            rest.remove(following)
            block.append(following)
        result.append(block)
    return result


def reading_order(lines: list[Line]) -> str:
    """The text of a photo as paragraphs, turned upright first if the pack was photographed sideways."""
    sideways = sum(len(l.text) for l in lines if l.height >= 1.5 * l.width and len(l.text) > 3)
    upright = sum(len(l.text) for l in lines if l.height < 1.5 * l.width)
    best, most = "", -1
    for turns in (1, 3) if sideways > upright else (0,):
        level = straighten([l for l in turn(lines, turns) if l.height < 1.5 * l.width or len(l.text) <= 3])
        grouped = blocks(level)
        # Turned the right way, the ingredients come after their heading and not before it.
        after = max(
            (sum(len(l.text) for l in b[i:]) for b in grouped for i, l in enumerate(b) if _HEADING.search(l.text)),
            default=0,
        )
        if after > most:
            most = after
            best = "\n\n".join("\n".join(clean(l.text) for l in b) for b in grouped)
    return best
