"""Turn positioned OCR text into candidate values for each nutrient.

The parser does not decide on one value. For every nutrient it collects every reading the photo
supports, each with a penalty for how indirect it is, and leaves the choice to `reconcile`, which
can see whether the numbers fit together.
"""

from __future__ import annotations

import difflib
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field, replace

import numpy as np

from .ocr import Line

# Order matters: the first pattern that matches at a position wins.
LABELS: list[tuple[str, str]] = [
    ("energy_from_fat", r"(?:energy|calories?)\s*from\s*fat"),
    ("saturated_fat_g", r"(?:of\s*which\s*)?-?\s*saturate[sd]?(?:\s*fat(?:ty)?(?:\s*acids?)?)?"
                        r"|sat\.?\s*fat|\bsfa\b|\bsatur(?:i|ati)\b"),
    ("trans_fat_g", r"trans[\s-]*(?:fat(?:ty)?(?:\s*acids?)?)?\b"),
    ("other", r"(?:mono|poly)[\s-]*un\s*saturate[sd]?(?:\s*fat(?:ty)?(?:\s*acids?)?)?"
              r"|\b[mp]ufa\b|omega|cholesterol|vitamin|calcium|\biron\b|potassium|polyols?"
              r"|magnesium|phosph|\bzinc\b|starch|caffeine|taurine|moisture|\bash\b"),
    ("added_sugars_g", r"added\s*sugars?|incl\w*\s*[\d.]+\s*g\s*added\s*sugars?"),
    ("sugars_g", r"(?:total|of\s*which|natural)?\s*-?\s*sugars?\b|\bzuccher[oi]\b|\bsucres?\b"),
    ("fibre_g", r"(?:total\s*)?(?:dietary\s*|crude\s*)?fib(?:re|er)s?"),
    ("fat_g", r"(?:total\s*)?\bfats?\b(?:,?\s*total)?|total\s*fats?|\blipid[eo]?s?\b|\bgrass[oi]\b"),
    (
        "carbohydrate_g",
        r"(?:total\s*|available\s*|net\s*)?carbohydrates?|\bcarboidrati\b|\bglucides\b"
        r"|\btotal\s*carb\w*|\bcarbs?\b",
    ),
    ("protein_g", r"(?:total\s*)?prot[eé]ines?|(?:total\s*)?proteins?"),
    ("sodium_mg", r"\bsodi(?:um|o)\b"),
    ("salt_g", r"\bsalt\b"),
    ("energy_kcal", r"energy(?:\s*value)?|calories?|calorific\s*value"),
]  # fmt: skip
LABEL_RE = re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in LABELS), re.I)
US_ADDED_RE = re.compile(r"incl\w*\s*(\d+(?:\.\d+)?)\s*g?\s*(?:of\s*)?added", re.I)

NUMBER_RE = re.compile(
    r"(?P<less><|less\s*than)?\s*(?<![\d.,A-Za-z])"
    r"(?P<number>\d{1,3},\d{3}(?!\d)|\d+(?:\s?[.,]\s?\d+)?|[Oo](?=\s*m?g\b)|nil\b)"
    r"\s*(?P<unit>k\s*cal|cal|kj|mcg|µg|mg|gm|g|%|ml|I\.?U)?(?![A-Za-z]{2,}|\d)",
    re.I,
)
PER_100_RE = re.compile(
    r"(?<!g/)(?<!g /)(?<!m/)(?:\b(?:per|for|in|each)?\s*/?\s*1[0O]{2}\s?\.?\s*(?:gms?|gr|g|ml)\b)|per\s*1[0O]{2}\b",
    re.I,
)
PER_SERVE_RE = re.compile(
    r"per\s*(?:\d\s*)?(?:serv|port|porz|piece|pack|bottle|sachet|bar|tbsp|cup|unit)\w*|/\s*serv\w*"
    r"|(?:per\s*)?(?<!\d)(?!1[0O]{2}\s*(?:g|m))\d{1,3}(?:\.\d+)?\s*(?:g|ml)\s*(?=serv)"
    r"|per\s*\(?(?!1[0O]{2}\b)\d{1,3}(?:\.\d+)?\s*(?:gm|g|ml)\b|(?:amount|quantity)\s*(?:per|/)\s*serv\w*",
    re.I,
)
PERCENT_RE = re.compile(
    r"(?:per\s*serv\w*\s*)?%\W{0,3}(?:rda|dv|ri|gda|nrv|daily|contribution|per)\w*(?:\W{0,4}(?:per\s*)?serv\w*)?"
    r"|(?:per\s*serv\w*\W{0,3})?\brda\b(?:\W{0,4}(?:per\s*)?serv\w*)?|daily\s*value",
    re.I,
)
SERVING_RES = [
    re.compile(p, re.I)
    for p in (
        r"serv\w*\s*(?:size|quantity|portion)?[^0-9]{0,18}(?:\d+(?:\s*/\s*\d+)?\s*(?:tbsp|tsp|cup|pie|bis|coo|sli|pcs?|bar|pack|sach)[^(]{0,14})?\(?\s*(\d+(?:\.\d+)?)\s*(?:gm|g|ml)\b",
        r"per\s*(?:serv\w*|portion|piece|pack)?[^0-9]{0,6}(?:\d+\s*[a-z]+\s*)?\(?\s*(?!100\b)(\d+(?:\.\d+)?)\s*(?:gm|g|ml)\b",
        r"(\d+(?:\.\d+)?)\s*(?:gm|g|ml)\)?\s*(?:per\s*)?serv",
    )
]  # fmt: skip
DEFAULT_UNIT = {"sodium_mg": "mg", "energy_kcal": "kcal"}
UNIT_TO_GRAMS = {"g": 1.0, "gm": 1.0, "mg": 1e-3, "mcg": 1e-6, "µg": 1e-6}
KJ_PER_KCAL = 4.184


@dataclass(frozen=True)
class Candidate:
    """One possible per-100 value for a nutrient, with the reasoning needed to trust or doubt it."""

    value: float
    penalty: float
    source: str  # "per_100", "from_serving", "unknown_basis"
    printed: str  # what the OCR saw
    score: float  # OCR confidence
    repair: str | None = None


@dataclass
class Reading:
    """Everything the parser got out of one photo."""

    candidates: dict[str, list[Candidate]] = field(default_factory=lambda: defaultdict(list))
    serving_size: float | None = None
    is_liquid: bool = False
    labels_found: int = 0
    table_box: tuple[float, float, float, float] | None = None
    text_height: float = 0.0


@dataclass
class _Span:
    x: float
    y: float
    left: float
    right: float
    height: float
    text: str
    score: float
    line: int
    start: int
    kind: str = ""
    slope: float = 0.0  # local tilt of the row, from this and neighbouring lines

    def row_y(self, x: float) -> float:
        """Height of this row at another x, following the local tilt."""
        return self.y + self.slope * (x - self.x)


def clean(text: str) -> str:
    """Normalise the characters OCR and packaging use interchangeably."""
    table = str.maketrans({"（": "(", "）": ")", "，": ",", "：": ":", "％": "%", "·": ".", "|": " "})  # noqa: RUF001
    text = text.translate(table)
    text = re.sub(r"\(\s*9\s*\)", "(g)", text)  # the unit in "Protein (g)" is often read as a 9
    text = re.sub(r"\(\s*m\s*9\s*\)", "(mg)", text)
    return re.sub(r"[A-Za-z]{5,}", _fix_word, text)


VOCABULARY = (
    "energy", "calories", "protein", "carbohydrate", "carbohydrates", "sugars", "sugar", "saturated",
    "unsaturated", "cholesterol", "sodium", "dietary", "fibre", "fiber", "serving", "trans",
)  # fmt: skip


def _fix_word(match: re.Match[str]) -> str:
    """Repair near-misses of the few words the parser relies on ('Carbobydrates')."""
    word = match[0].lower()
    if word in VOCABULARY or "unsat" in word:
        return match[0]
    close = difflib.get_close_matches(word, VOCABULARY, n=1, cutoff=0.82)
    return close[0] if close and abs(len(close[0]) - len(word)) <= 1 else match[0]


def straighten(lines: list[Line]) -> list[Line]:
    """Rotate all coordinates by the text's dominant tilt so that rows become horizontal."""
    wide = [l for l in lines if l.width > 2 * l.height and abs(l.angle) < 0.6]
    if not wide:
        return lines
    order = sorted(wide, key=lambda l: l.angle)
    weights = np.cumsum([l.width for l in order])
    tilt = order[int(np.searchsorted(weights, weights[-1] / 2))].angle
    c, s = math.cos(-tilt), math.sin(-tilt)
    return [
        Line(l.text, l.cx * c - l.cy * s, l.cx * s + l.cy * c, l.width, l.height, l.angle - tilt, l.score)
        for l in lines
    ]


def _span(line: Line, index: int, start: int, end: int, kind: str = "") -> _Span:
    """Locate a slice of a line, assuming evenly spaced characters."""
    per_char = line.width / max(1, len(line.text))
    offset = (start + end) / 2 * per_char - line.width / 2
    half = (end - start) * per_char / 2
    x = line.cx + offset * math.cos(line.angle)
    y = line.cy + offset * math.sin(line.angle)
    return _Span(x, y, x - half, x + half, line.height, line.text[start:end], line.score, index, start, kind)


def _number(match: re.Match[str]) -> float:
    raw = match["number"].lower().replace(" ", "")
    if raw in {"o", "nil"}:
        return 0.0
    if re.fullmatch(r"\d{1,3},\d{3}", raw):
        return float(raw.replace(",", ""))
    return float(raw.replace(",", "."))


def rows_as_text(lines: list[Line]) -> str:
    """Join lines into rows of text, for facts that are written as phrases (serving size)."""
    rows: list[list[Line]] = []
    for line in sorted(lines, key=lambda l: l.cy):
        for row in rows[-6:]:
            if abs(row[-1].cy - line.cy) < 0.5 * min(row[-1].height, line.height):
                row.append(line)
                break
        else:
            rows.append([line])
    return "\n".join(" ".join(l.text for l in sorted(row, key=lambda l: l.cx)) for row in rows)


def _find_serving(text: str) -> float | None:
    for pattern in SERVING_RES:
        for match in pattern.finditer(text):
            size = float(match[1])
            if size == 100 and re.search(r"per\s*$", text[: match.start(1)], re.I):
                continue  # "Per serving | Per 100 g" on one row
            if 1 <= size <= 1000:
                return size
    # "Per Serving" with "(53 g)" printed underneath, or "1 bag (25g)".
    sizes = [float(m[1]) for m in re.finditer(r"\(\s*(\d+(?:\.\d+)?)\s*(?:gm|g|ml)\s*\)", text, re.I)]
    sizes = [size for size in sizes if 1 <= size <= 1000 and size != 100]
    return sizes[0] if sizes else None


def _serving_beside(lines: list[Line]) -> float | None:
    """The amount printed to the right of "Serving size", on packs too curved to join rows."""
    for title in lines:
        if not re.search(r"serving\s*size(?!.*\d)", title.text, re.I):
            continue
        beside = [
            (abs(l.cy - title.cy) + 0.1 * (l.cx - title.cx), float(match[1]))
            for l in lines
            if l.cx > title.cx and abs(l.cy - title.cy) < 1.5 * title.height
            for match in [re.fullmatch(r"\W*(\d+(?:\.\d+)?)\s*(?:gm|g|ml)\W*", l.text, re.I)]
            if match and 1 <= float(match[1]) <= 1000
        ]
        if beside:
            return min(beside)[1]
    return None


def _to_base_unit(nutrient: str, value: float, unit: str) -> float | None:
    """Convert to the unit in the nutrient's name (g, mg or kcal)."""
    if nutrient == "energy_kcal":
        if unit == "kj":
            return value / KJ_PER_KCAL
        return value if unit in {"kcal", "cal"} else None
    if unit not in UNIT_TO_GRAMS:
        return None
    grams = value * UNIT_TO_GRAMS[unit]
    return grams * 1000 if nutrient == "sodium_mg" else grams


def _label_unit(text_after_label: str) -> str:
    """The unit printed in the row heading, such as 'Protein (g)'. Empty if there is none."""
    match = re.match(r"[^\d]{0,14}?\b(k\s*cal|kj|mg|mcg|gm|g)\b(?!\s*/)", text_after_label, re.I)
    if match:
        return match[1].lower().replace(" ", "")
    return ""


def turn(lines: list[Line], quarter_turns: int) -> list[Line]:
    """Rotate coordinates anticlockwise, as if the photo had been turned before reading."""
    for _ in range(quarter_turns % 4):
        lines = [Line(l.text, l.cy, -l.cx, l.height, l.width, l.angle, l.score) for l in lines]
    return lines


def _as_paragraph(lines: list[Line]) -> list[Line]:
    """Join a run-on declaration ("Energy 519 kcal, Protein 5.4 g, ...") into one long line."""
    hits = [l for l in lines if len(LABEL_RE.findall(l.text)) >= 2]
    if not hits:
        return lines
    height = float(np.median([l.height for l in hits]))
    top, bottom = min(l.cy for l in hits) - 3 * height, max(l.cy for l in hits) + 2 * height
    left = min(l.cx - l.width / 2 for l in hits) - 2 * height
    right = max(l.cx + l.width / 2 for l in hits)
    block = [l for l in lines if top < l.cy < bottom and left <= l.cx - l.width / 2 < right]
    text = rows_as_text(block).replace("\n", " ")
    widest = max(block, key=lambda l: l.width)
    score = float(np.mean([l.score for l in block]))
    return [Line(text, widest.cx, (top + bottom) / 2, right - left, height, 0.0, score)]


def parse(raw_lines: list[Line], layout: str = "rows", slope: float = 0.0) -> Reading:
    """Collect candidate per-100 g (or ml) values from OCR lines.

    `layout` says where a nutrient's value sits: to its right ("rows"), to its
    right on a row with its own tilt ("tilted rows", for curved packs), under it ("columns"), or
    right after it in running text ("paragraph"). `slope` tilts the rows, for photos taken at an
    angle where the text itself looks level but names and values have drifted apart.
    """
    lines = straighten(
        [
            Line(clean(l.text), l.cx, l.cy, l.width, l.height, l.angle, l.score)
            for l in raw_lines
            if l.height < 1.5 * l.width or len(l.text) <= 3  # skip text that runs the other way
        ]
    )
    reading = Reading()
    text = rows_as_text(lines)
    reading.serving_size = _find_serving(text) or _serving_beside(lines)
    has_per_100 = bool(PER_100_RE.search(text))
    has_per_serve = bool(PER_SERVE_RE.search(text))
    if not has_per_100 and _facts_panel(text):
        has_per_serve = True  # the American layout is always per serving
    reading.is_liquid = bool(re.search(r"(?:per|/)?\s*1[0O]{2}\s*ml", text, re.I))

    box_lines = lines
    if layout == "paragraph":
        lines = _as_paragraph(lines)
    labels: list[_Span] = []
    headers: list[_Span] = []
    numbers: list[tuple[_Span, re.Match[str]]] = []
    for i, line in enumerate(lines):
        taken: list[tuple[int, int]] = []
        for kind, pattern in (("percent", PERCENT_RE), ("per_100", PER_100_RE), ("serve", PER_SERVE_RE)):
            for match in pattern.finditer(line.text):
                if any(a < match.end() and match.start() < b for a, b in taken):
                    continue
                taken.append(match.span())
                headers.append(_span(line, i, *match.span(), kind))
        for match in LABEL_RE.finditer(line.text):
            kind = match.lastgroup or "other"
            if kind == "added_sugars_g" and US_ADDED_RE.search(line.text):
                continue
            labels.append(_span(line, i, *match.span(), kind))
        for match in NUMBER_RE.finditer(line.text):
            if any(a < match.end("number") and match.start("number") < b for a, b in taken):
                continue
            numbers.append((_span(line, i, *match.span()), match))
        us_added = US_ADDED_RE.search(line.text)
        if us_added:
            span = _span(line, i, us_added.start(), us_added.end(), "added_sugars_g")
            _add(reading, "added_sugars_g", float(us_added[1]), "g", "serve", False, span, us_added[0])

    if layout == "tilted rows":
        _set_slopes(labels, lines)
    elif slope:
        for label in labels:
            label.slope = slope
    wanted = [l for l in labels if l.kind not in {"other", "energy_from_fat"}]
    reading.labels_found = len({l.kind for l in wanted})
    if wanted:
        spots = [
            _span(l, i, *m.span(), m.lastgroup or "")
            for i, l in enumerate(box_lines)
            for m in LABEL_RE.finditer(l.text)
        ]
        _locate_table(reading, spots, [n for n, _ in numbers], box_lines)

    if has_per_100 and (has_per_serve or _facts_panel(text) or reading.serving_size) and wanted:
        # "13 g/100 g" in a claim under the table says nothing about the table itself.
        has_per_100 = any(
            h.kind == "per_100" and len({l.kind for l in wanted if l.y > h.y - 0.5 * h.height}) >= 3 for h in headers
        )
        has_per_serve = has_per_serve or not has_per_100

    by_label = _assign_below(labels, numbers) if layout == "columns" else _assign(labels, numbers)
    paired, serving_size = _pair_columns(labels, by_label, headers, reading.serving_size)
    if serving_size is not None and (
        reading.serving_size is None or abs(serving_size / reading.serving_size - 1) > 0.05
    ):
        reading.serving_size = serving_size  # the columns themselves say how large a serving is
    for index, label in enumerate(labels):
        if label.kind in {"other", "energy_from_fat"}:
            continue
        after = lines[label.line].text[label.start + len(label.text) :]
        unit = _label_unit(after)
        values = by_label.get(index, [])
        usable = [
            (span, match)
            for span, match in values
            if (match["unit"] or "") not in {"%", "ml", "IU"} and "%" not in (match["unit"] or "")
        ]
        if len(usable) > 1 and usable[0][1][0].strip() == "9" and usable[0][0].line == label.line:
            usable = usable[1:]  # "Protein g | 7.7" read as "Protein 9 | 7.7"
        columns = _column_kinds(label, usable, headers, has_per_100, has_per_serve)
        for position, ((span, match), (kind, certain)) in enumerate(zip(usable, columns, strict=True)):
            kind, certain = paired.get(id(span), (kind, certain))
            if kind == "percent":
                continue
            printed_unit = (match["unit"] or "").lower().replace(" ", "")
            nutrient = "sodium_mg" if label.kind == "salt_g" else label.kind
            value, value_unit = _number(match), printed_unit or unit
            if label.kind == "salt_g":
                value /= 2.5  # salt is 40% sodium by weight
            _add(
                reading, nutrient, value, value_unit, kind, certain, span, match[0].strip(),
                extra=0.4 * position, unit_was_printed=bool(printed_unit), in_pair=paired.get(id(span), ("", False))[1],
            )  # fmt: skip
    if paired:
        _use_agreement(reading)
    return reading


def _facts_panel(text: str) -> bool:
    """The American panel ("Nutrition Facts ... Calories"), whose numbers are always per serving."""
    return bool(
        re.search(r"(?:nutrition|supplement)\w*\s*facts", text, re.I) and re.search(r"\bcalories\b", text, re.I)
    )


def _pair_columns(
    labels: list[_Span],
    by_label: dict[int, list[tuple[_Span, re.Match[str]]]],
    headers: list[_Span],
    serving_size: float | None,
) -> tuple[dict[int, tuple[str, bool]], float | None]:
    """Tell per-100 and per-serving numbers apart by their ratio.

    Returns the basis by span id, and the serving size that the ratio implies.

    When a pack prints both, every nutrient has two numbers that differ by the same factor, the
    serving size over 100. Percentages of a daily value do not behave like that. This works where
    headings are cut off or merged, and also when the two sets are in separate tables.
    """
    printed: dict[str, list[tuple[_Span, float, float, str]]] = defaultdict(list)
    for index, values in by_label.items():
        kind = labels[index].kind
        if kind in {"other", "energy_from_fat"}:
            continue
        for span, match in values:
            unit = (match["unit"] or "").lower().replace(" ", "")
            if unit == "%":
                continue
            value = _number(match)
            decimals = len(re.sub(r"\s", "", match["number"]).replace(",", ".").partition(".")[2])
            rounding = 0.5 * 10**-decimals / value if value else 1.0
            if rounding < 0.08:
                printed[kind].append((span, value, rounding, "kj" if unit == "kj" else ""))

    votes = []  # (ratio, tolerance, nutrient, smaller, larger)
    for kind, found in printed.items():
        for i, (span_a, a, round_a, unit_a) in enumerate(found):
            for span_b, b, round_b, unit_b in found[i + 1 :]:
                if unit_a == unit_b and a != b:
                    (small, low), (large, high) = sorted([(a, span_a), (b, span_b)], key=lambda pair: pair[0])
                    votes.append((small / large, 0.01 + round_a + round_b, kind, low, high, small))

    best: list[tuple[float, float, str, _Span, _Span, float]] = []
    best_rank = (0, 0.0)
    for ratio, *_ in votes:
        if ratio > 0.93:
            continue
        group = [v for v in votes if abs(v[0] / ratio - 1) < v[1]]
        support = len({(v[2], v[5]) for v in group}) if len({v[5] for v in group}) > 1 else 1
        fits = serving_size is not None and (
            abs(ratio * 100 / serving_size - 1) < 0.05 or abs(100 / ratio / serving_size - 1) < 0.05
        )
        if len({v[2] for v in group}) < (3 if fits else 4):
            continue
        rank = (support + 2 * fits, -sum(abs(v[0] / ratio - 1) for v in group))
        if rank > best_rank:
            best, best_rank = group, rank
    if not best:
        return {}, None

    ratio = float(np.median([v[0] for v in best]))
    small_is_serving = True  # servings are usually under 100 g
    if serving_size is not None and abs(100 / ratio / serving_size - 1) < 0.05:
        small_is_serving = False
    elif serving_size is None or abs(ratio * 100 / serving_size - 1) >= 0.05:
        amounts = [h for h in headers if h.kind in {"per_100", "serve"}]
        agree = 0
        for _, _, _, low, high, _ in best:
            for span, basis in ((low, "serve"), (high, "per_100")):
                over = [h for h in amounts if h.y < span.y and h.left - span.height < span.x < h.right + span.height]
                if over:
                    agree += 1 if max(over, key=lambda h: h.y).kind == basis else -1
        small_is_serving = agree >= 0

    known: dict[int, tuple[str, bool]] = {}
    anchors: list[tuple[_Span, str]] = []
    for _, _, _, low, high, _ in best:
        for span, is_small in ((low, True), (high, False)):
            basis = "serve" if is_small == small_is_serving else "per_100"
            known[id(span)] = (basis, True)
            anchors.append((span, basis))
    # A number whose partner was not read takes the basis of the nearest column.
    for found in printed.values():
        for span, *_ in found:
            if id(span) not in known:
                near = min(anchors, key=lambda a: abs(a[0].x - span.x) + 0.3 * abs(a[0].y - span.y))
                if abs(near[0].x - span.x) < 2 * span.height:
                    known[id(span)] = (near[1], False)
    return known, round(100 * ratio if small_is_serving else 100 / ratio, 1)


def _use_agreement(reading: Reading) -> None:
    """Where both columns were read, trust values on which they agree over those they do not."""
    for nutrient, candidates in reading.candidates.items():
        direct = [c for c in candidates if c.source == "per_100"]
        scaled = [c for c in candidates if c.source == "from_serving"]
        agreed = {
            id(c) for a in direct for b in scaled if abs(a.value - b.value) <= 0.02 * a.value + 0.03 for c in (a, b)
        }
        if agreed:
            reading.candidates[nutrient] = [
                replace(c, penalty=0.4 * c.penalty if id(c) in agreed else c.penalty + 0.7) for c in candidates
            ]


def _set_slopes(labels: list[_Span], lines: list[Line]) -> None:
    """Curved packs and perspective tilt each row differently, so estimate it row by row."""
    wide = [l for l in lines if l.width > 4 * l.height and abs(l.angle) < 0.5]
    if not wide:
        return
    for label in labels:
        near = sorted(wide, key=lambda l: abs(l.cy - label.y) + 0.3 * abs(l.cx - label.x))[:5]
        label.slope = math.tan(float(np.median([l.angle for l in near])))


def _locate_table(reading: Reading, labels: list[_Span], numbers: list[_Span], lines: list[Line]) -> None:
    heights = sorted(l.height for l in labels)
    height = heights[len(heights) // 2]
    ys = np.array([l.y for l in labels])
    middle = float(np.median(ys))
    near = [l for l in labels if abs(l.y - middle) < 22 * height]
    top, bottom = min(l.y for l in near), max(l.y for l in near)
    left = min(l.left for l in near)
    right = max(
        [l.right for l in near]
        + [n.right for n in numbers if top - height < n.y < bottom + height and n.x > left and n.x < left + 45 * height]
    )
    reading.text_height = height
    reading.table_box = (left - 2 * height, top - 6 * height, right + 3 * height, bottom + 3 * height)


def _assign(
    labels: list[_Span], numbers: list[tuple[_Span, re.Match[str]]]
) -> dict[int, list[tuple[_Span, re.Match[str]]]]:
    """Give every number to the label it belongs to: same line first, else the nearest row."""
    result: dict[int, list[tuple[_Span, re.Match[str]]]] = defaultdict(list)
    lines_with_labels = {l.line for l in labels}
    used: set[int] = set()
    for number, match in numbers:
        best, best_cost = None, math.inf
        for i, label in enumerate(labels):
            if label.line == number.line:
                if label.start < number.start:
                    cost = (number.start - label.start) * 1e-6
                else:
                    continue
            elif number.line in lines_with_labels and any(
                l.line == number.line and l.start < number.start for l in labels
            ):
                continue
            else:
                dx = number.x - label.right
                dy = abs(number.y - label.row_y(number.x)) / max(label.height, 1)
                if dx < -0.3 * label.height or dy > 0.75:
                    continue
                cost = dy + dx / (60 * label.height)
            if cost < best_cost:
                best, best_cost = i, cost
        if best is not None:
            result[best].append((number, match))
            used.add(id(number))
    # A row whose name wraps over several lines has its value further down, at the middle of the cell.
    for number, match in numbers:
        if id(number) in used:
            continue
        above = [
            (number.y - l.row_y(number.x), i)
            for i, l in enumerate(labels)
            if 0 < number.y - l.row_y(number.x) < 2.8 * l.height and number.x > l.right and i not in result
        ]
        if above:
            result[min(above)[1]].append((number, match))
    for values in result.values():
        values.sort(key=lambda pair: pair[0].x)
    return result


def _assign_below(
    labels: list[_Span], numbers: list[tuple[_Span, re.Match[str]]]
) -> dict[int, list[tuple[_Span, re.Match[str]]]]:
    """For tables printed sideways: each number belongs to the heading straight above it."""
    result: dict[int, list[tuple[_Span, re.Match[str]]]] = defaultdict(list)
    for number, match in numbers:
        above = [
            (abs(number.x - l.x) + 0.2 * (number.y - l.y), i)
            for i, l in enumerate(labels)
            if 0.5 * l.height < number.y - l.y < 3 * l.height and l.left - l.height < number.x < l.right + l.height
        ]
        if above:
            result[min(above)[1]].append((number, match))
    for values in result.values():
        values.sort(key=lambda pair: pair[0].y)
    return result


def _column_kinds(
    label: _Span,
    values: list[tuple[_Span, re.Match[str]]],
    headers: list[_Span],
    has_per_100: bool,
    has_per_serve: bool,
) -> list[tuple[str, bool]]:
    """Say for each value whether it is per 100 g, per serving or a percentage."""
    above = [h for h in headers if h.y < label.y + 0.5 * label.height and label.y - h.y < 40 * label.height]
    columns = [h for h in above if h.x > label.left + 2 * label.height]
    kinds: list[tuple[str, bool]] = []
    tables = [h for h in above if h not in columns]
    for span, match in values:
        before = [h for h in headers if h.line == span.line and h.start < label.start]
        if match["unit"]:
            before = [h for h in before if h.kind != "percent"]
        if span.line == label.line and before:
            kinds.append((max(before, key=lambda h: h.start).kind, True))
        elif columns and "per_100" in {h.kind for h in above}:
            kinds.append((_kind_at(span, bool(match["unit"]), columns, tables), True))
        elif has_per_100 and not has_per_serve:
            kinds.append(("per_100", True))
        elif has_per_serve and not has_per_100:
            kinds.append(("serve", True))
        elif has_per_100:
            kinds.append(("per_100", False))
        else:
            kinds.append(("unknown", False))
    return kinds


def _kind_at(value: _Span, has_unit: bool, columns: list[_Span], tables: list[_Span]) -> str:
    """The basis of a value: the heading above it, or else the one that covers the whole table."""
    # Something printed in grams cannot be a percentage, whatever column it seems to be in.
    columns = [h for h in columns if h.kind != "percent" or not has_unit]
    # Rows drift sideways on curved packs. Give amounts the benefit of the doubt, percentages none.
    over = [
        h
        for h in columns
        for slack in [0 if h.kind == "percent" else value.height]
        if h.left - slack < value.x < h.right + slack
    ]
    if over:
        return min(over, key=lambda h: abs(h.x - value.x) + 0.15 * abs(h.y - value.y)).kind
    amounts = [h for h in columns if h.kind != "percent"]
    general = [h for h in tables if h.kind != "percent"]
    if general and all(h.x > value.x for h in amounts):
        return max(general, key=lambda h: h.y).kind  # "Amount per 100 g" printed over the names
    if amounts:
        return min(amounts, key=lambda h: abs(h.x - value.x) + 0.15 * abs(h.y - value.y)).kind
    return "per_100"


def _add(
    reading: Reading,
    nutrient: str,
    value: float,
    unit: str,
    kind: str,
    certain: bool,
    span: _Span,
    printed: str,
    extra: float = 0.0,
    unit_was_printed: bool = False,
    in_pair: bool = False,
) -> None:
    base = extra + (1 - span.score) + (0 if certain or kind == "serve" else 0.3)
    if unit == "kj":
        base += 0.1
    # "5g" often comes out as "59". Only believable where no unit was printed anywhere in the row.
    misread_g = unit == "" and not in_pair and re.fullmatch(r"\d+(\.\d+)?9", printed) is not None
    unit_missing = unit == ""
    unit = unit or DEFAULT_UNIT.get(nutrient, "g")
    converted = _to_base_unit(nutrient, value, unit)
    if converted is None:
        return
    if unit_missing and printed in {"60", "00"} and nutrient != "energy_kcal":
        reading.candidates[nutrient].append(
            Candidate(
                0.0, base + 0.3, kind if kind == "per_100" else "unknown_basis", printed, span.score, "0g read as 60"
            )
        )
        base += 1.0
    if misread_g and nutrient != "energy_kcal":
        base += 1.0
    else:
        misread_g = False

    def put(amount: float, penalty: float, source: str, repair: str | None = None) -> None:
        reading.candidates[nutrient].append(Candidate(round(amount, 3), penalty, source, printed, span.score, repair))

    options: list[tuple[float, float, str]] = []
    if kind == "serve":
        if reading.serving_size:
            options.append((100 / reading.serving_size, base + 0.8, "from_serving"))
        options.append((1.0, base + (2.0 if reading.serving_size else 1.0), "unknown_basis"))
    else:
        options.append((1.0, base + (0 if kind == "per_100" else 0.8), kind if kind == "per_100" else "unknown_basis"))
        if kind != "per_100" and reading.serving_size:
            options.append((100 / reading.serving_size, base + 1.2, "from_serving"))
    for factor, penalty, source in options:
        put(converted * factor, penalty, source)
        digits = re.sub(r"\D", "", printed)
        if "." not in printed and "," not in printed and len(digits) >= 2:
            if digits.startswith("0") and len(digits) == 2:
                put(converted * factor / 10, penalty - 0.2, source, "lost decimal point")
            else:
                put(converted * factor / 10, penalty + 2.5, source, "lost decimal point")
                if len(digits) >= 3:
                    put(converted * factor / 100, penalty + 3.0, source, "lost decimal point")
        if misread_g:
            put(converted * factor * _drop_last(printed), penalty - 0.7, source, "unit g read as 9")


def _drop_last(printed: str) -> float:
    """Ratio between a number without its final digit and the number itself."""
    number = re.sub(r"[^\d.]", "", printed.replace(",", "."))
    shorter = number[:-1].rstrip(".")
    return float(shorter or 0) / float(number) if float(number) else 1.0
