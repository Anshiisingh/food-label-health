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


def _join_rows(lines: list[Line], widest_gap: float = 1.2) -> list[Line]:
    """Join pieces of one printed line that OCR returned separately."""
    rows: list[Line] = []
    for line in sorted(lines, key=_left):
        for i, row in enumerate(rows):
            size = min(row.height, line.height)
            gap = _left(line) - _right(row)
            if abs(row.cy - line.cy) < 0.4 * size and -size < gap < widest_gap * size:
                left, right = _left(row), max(_right(row), _right(line))
                rows[i] = Line(
                    f"{row.text} {line.text}", (left + right) / 2, line.cy, right - left,
                    max(row.height, line.height), 0.0, min(row.score, line.score),
                )  # fmt: skip
                break
        else:
            rows.append(line)
    return rows


def blocks(lines: list[Line], size_ratio: float = 2, widest_gap: float = 1.2) -> list[list[Line]]:
    """Group lines into paragraphs: each line is followed by the nearest one below that lines up with it.

    `size_ratio` is how much larger one line may be printed than the next, and `widest_gap` how far apart
    two pieces of one line may be, as a share of the height of the print.
    """
    rest = sorted(_join_rows(lines, widest_gap), key=lambda l: l.cy)
    result = []
    while rest:
        block = [rest.pop(0)]
        while True:
            last = block[-1]
            below = [
                l
                for l in rest
                if 0.3 * last.height < l.cy - last.cy < 2.2 * max(last.height, l.height)
                and 1 / size_ratio < l.height / last.height < size_ratio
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


_OPENS = re.compile(r"^\W*(?:no|zero|low|high|0\s*%?|(?:rich|high)\s*in|source\s*of|with|made\s*with)\W*$", re.I)


def badges(lines: list[Line]) -> str:
    """The text on the front of a pack, one row for each badge or slogan.

    Claims are stacked in small badges ("RICH / IN / FIBRE") that sit side by side and point in different
    directions, so each group of lines is read by itself and the sideways ones are kept too.
    """
    rows: list[str] = []
    for turns in (0, 1, 3):
        if turns == 0:
            facing = [l for l in lines if l.height < 1.5 * l.width or len(l.text) <= 3]
        else:
            facing = [l for l in turn(lines, turns) if l.height < 1.5 * l.width and len(l.text) > 3]
            facing = [l for l in facing if l.width >= 1.5 * l.height]
        if not facing:
            continue
        groups = blocks(straighten(facing), size_ratio=3.5, widest_gap=0.8)
        texts = [" ".join(clean(l.text) for l in group) for group in groups]
        used: set[int] = set()
        for i, group in enumerate(groups):
            if not _OPENS.match(texts[i]):
                continue
            # One large "NO" with the things it applies to listed on its right.
            word = group[-1]
            beside = [
                (_left(other[0]) - _right(word), k)
                for k, other in enumerate(groups)
                if k != i
                and k not in used
                and -0.3 * word.height < _left(other[0]) - _right(word) < 2.5 * word.height
                and other[0].cy - other[0].height < word.cy < other[-1].cy + other[-1].height
            ]
            if beside:
                _, k = min(beside)
                texts[i] = f"{texts[i]} {texts[k]}"
                used.add(k)
        rows += [text for k, text in enumerate(texts) if k not in used and len(text) > 1]
    return "\n".join(dict.fromkeys(rows))
