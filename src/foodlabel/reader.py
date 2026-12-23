"""The whole path from photo to nutrition panel: OCR, find the table, zoom in, read again."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from . import imaging
from .layout import reading_order
from .ocr import Engine, Line
from .parse import Reading, parse, turn
from .reconcile import Panel, check, energy_mismatch, explain, reconcile

FIRST_PASS_SIDE = 2000
GOOD_TEXT_HEIGHT = 34.0  # pixels; the recognition model works on 48-pixel-high strips
# (layout, row slope, handicap): unusual readings of the page must earn their place.
LAYOUTS = (
    ("rows", 0.0, 0.0),
    ("tilted rows", 0.0, 0.0),
    *(("rows", slope, 0.5 + 5 * abs(slope)) for slope in (-0.12, -0.08, -0.04, 0.04, 0.08, 0.12)),
    ("paragraph", 0.0, 0.5),
    ("columns", 0.0, 0.5),
)


@dataclass
class LabelResult:
    panel: Panel
    reading: Reading
    turns: int
    layout: str
    zoomed: bool = False
    text: str = ""  # everything on the photo in reading order, for finding the ingredients


def quality(panel: Panel) -> float:
    """How complete and self-consistent a panel is. Used only to compare readings of one photo."""
    score = float(len(panel.values))
    score -= 0.35 * sum(c.penalty for c in panel.chosen.values())
    score -= 1.5 * sum("Could not read" not in w for w in panel.warnings)
    v = panel.values
    if all(n in v for n in ("energy_kcal", "fat_g", "carbohydrate_g", "protein_g")):
        expected = 9 * v["fat_g"] + 4 * v["carbohydrate_g"] + 4 * v["protein_g"]
        if energy_mismatch(v["energy_kcal"], expected) < 1:
            score += 3
    return score


def interpret(lines: list[Line], constraints: bool = True) -> LabelResult:
    """Parse OCR lines under each orientation and layout and keep the most coherent panel."""
    sideways = sum(len(l.text) for l in lines if l.height >= 1.5 * l.width and len(l.text) > 3)
    upright = sum(len(l.text) for l in lines if l.height < 1.5 * l.width or len(l.text) <= 3)
    turns_to_try = [0] if sideways < 0.25 * upright else [0, 1, 3]
    best: LabelResult | None = None
    best_score = float("-inf")
    for turns in turns_to_try:
        turned = turn(lines, turns)
        for layout, slope, handicap in LAYOUTS:
            reading = parse(turned, layout, slope)
            panel = reconcile(reading, constraints)
            score = quality(panel) - handicap
            if score > best_score:
                best, best_score = LabelResult(panel, reading, turns, layout), score
    assert best is not None
    return best


def read_label(image: np.ndarray, engine: Engine, *, zoom: bool = True, constraints: bool = True) -> LabelResult:
    """Read a photo. `zoom` and `constraints` can be switched off to measure what they add."""
    small, scale = _shrink(image)
    lines = engine.read(small)
    result = _read_table(image, lines, scale, engine, zoom, constraints)
    result.text = reading_order(lines)
    return result


def read_ingredients(image: np.ndarray, engine: Engine) -> str:
    """The text of a photo in reading order."""
    return reading_order(engine.read(_shrink(image)[0]))


def _shrink(image: np.ndarray) -> tuple[np.ndarray, float]:
    scale = min(1.0, FIRST_PASS_SIDE / max(image.shape[:2]))
    if scale == 1:
        return image, scale
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), scale


def _read_table(
    image: np.ndarray, lines: list[Line], scale: float, engine: Engine, zoom: bool, constraints: bool
) -> LabelResult:
    first = interpret(lines, constraints)
    if not zoom or first.reading.table_box is None:
        return first

    crop = zoom_in(image, first, scale)
    if crop is None:
        return first
    second = interpret(engine.read(crop), constraints)
    second.zoomed = True
    second.reading.serving_size = second.reading.serving_size or first.reading.serving_size
    second.turns = first.turns
    if quality(second.panel) < quality(first.panel):
        return fill_gaps(first, second)
    return fill_gaps(second, first)


def fill_gaps(best: LabelResult, other: LabelResult) -> LabelResult:
    """Add nutrients only the other pass could read, if they do not contradict the panel."""
    panel = best.panel
    before = len(check(panel.values)[0])
    for nutrient, candidate in other.panel.chosen.items():
        if nutrient in panel.values:
            continue
        if len(check({**panel.values, nutrient: candidate.value})[0]) > before:
            continue
        panel.values[nutrient] = candidate.value
        panel.chosen[nutrient] = candidate
    explain(panel)
    return best


def zoom_in(image: np.ndarray, first: LabelResult, scale: float) -> np.ndarray | None:
    """Cut the table out of the full-resolution photo, upright and with even lighting."""
    assert first.reading.table_box is not None
    x0, y0, x1, y1 = first.reading.table_box
    upright = imaging.rotate(image, first.turns)
    height, width = upright.shape[:2]
    # `turn` rotates about the origin, so shift back into the picture's own coordinates.
    dx = width * scale if first.turns in (2, 3) else 0
    dy = height * scale if first.turns in (1, 2) else 0
    box = ((x0 + dx) / scale, (y0 + dy) / scale, (x1 + dx) / scale, (y1 + dy) / scale)
    if box[2] - box[0] < 40 or box[3] - box[1] < 40:
        return None
    text_height = first.reading.text_height / scale
    longest = max(box[2] - box[0], box[3] - box[1])
    factor = min(GOOD_TEXT_HEIGHT / max(text_height, 1), 3.0, FIRST_PASS_SIDE / longest)
    crop, _ = imaging.crop_and_enlarge(upright, box, factor)
    return imaging.even_lighting(crop) if crop.size else None
