"""Measure label reading on held-out photos, with each processing step switched on in turn.

Two references:

* `checked_labels.jsonl`: 140 photos whose tables were transcribed from the photo (see README). Values
  printed as "less than x" or "trace" are left out. The "second" set (44 photos) is the main result:
  it was transcribed after the parser was frozen and before the parser's output on it was seen. The
  "tuning" (60) and "first" (36) sets were each a fair test once, and their errors were then used to
  improve the parser, so their scores now flatter it.
* `labels.jsonl`: the values Open Food Facts contributors typed in. Larger, but some entries are
  wrong (per-serving numbers entered as per-100 g is the common one), so it understates accuracy.

A value counts as correct when it is within 2% of the reference (or within rounding for small
numbers). OCR output is cached, so only the first run is slow.

Usage: python eval/run_eval.py [--show-errors tuning]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pickle
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from foodlabel.ocr import Engine, Line, RapidEngine, TesseractEngine
from foodlabel.reader import read_label
from foodlabel.reconcile import NUTRIENTS

HERE = Path(__file__).parent
PHOTOS = HERE.parent / "data/labels"
CACHE = HERE.parent / "data/ocr_cache"
VARIANTS: dict[str, tuple[str, bool, bool]] = {
    # name: (engine, zoom, constraints)
    "Tesseract, one pass": ("tesseract", False, False),
    "Tesseract, full pipeline": ("tesseract", True, True),
    "PP-OCR, one pass": ("rapidocr", False, False),
    "PP-OCR + consistency search": ("rapidocr", False, True),
    "PP-OCR + zoom": ("rapidocr", True, False),
    "PP-OCR, full pipeline": ("rapidocr", True, True),
}
SMALL = {"energy_kcal": 1.0, "sodium_mg": 1.0}


class CachedEngine:
    """Remembers OCR output per image so that parser changes can be re-measured in seconds."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._engine: Engine | None = None

    def read(self, image: np.ndarray) -> list[Line]:
        path = CACHE / f"{self.name}-{hashlib.sha1(image.tobytes()).hexdigest()}.pkl"
        if path.exists():
            return pickle.loads(path.read_bytes())
        if self._engine is None:
            self._engine = RapidEngine(threads=1) if self.name == "rapidocr" else TesseractEngine()
        lines = self._engine.read(image)
        path.write_bytes(pickle.dumps(lines))
        return lines


_engines: dict[str, CachedEngine] = {}


def predict(job: tuple[str, str]) -> tuple[str, str, dict[str, float], list[str]]:
    code, variant = job
    engine_name, zoom, constraints = VARIANTS[variant]
    engine = _engines.setdefault(engine_name, CachedEngine(engine_name))
    image = cv2.imread(str(PHOTOS / f"{code}.jpg"))
    result = read_label(image, engine, zoom=zoom, constraints=constraints)
    return code, variant, result.panel.values, sorted(result.panel.review)


def close(nutrient: str, value: float, reference: float) -> bool:
    return abs(value - reference) <= max(0.02 * abs(reference), SMALL.get(nutrient, 0.06))


def score(references: dict[str, dict[str, float]], found: dict[str, tuple[dict[str, float], list[str]]]) -> dict:
    counts: Counter[str] = Counter()
    per_nutrient: dict[str, Counter[str]] = defaultdict(Counter)
    flagged = perfect = 0
    for code, reference in references.items():
        values, review = found[code]
        clean = True
        for nutrient, truth in reference.items():
            if nutrient not in values:
                outcome = "missing"
            elif close(nutrient, values[nutrient], truth):
                outcome = "correct"
            else:
                outcome = "wrong"
                flagged += nutrient in review
            clean &= outcome == "correct"
            counts[outcome] += 1
            per_nutrient[nutrient][outcome] += 1
        perfect += clean
    total = sum(counts.values())
    return {
        "labels": len(references),
        "values": total,
        "correct": round(counts["correct"] / total, 4),
        "wrong": round(counts["wrong"] / total, 4),
        "missing": round(counts["missing"] / total, 4),
        "wrong_values_flagged_for_review": round(flagged / max(1, counts["wrong"]), 4),
        "labels_fully_correct": round(perfect / len(references), 4),
        "correct_by_nutrient": {
            n: round(per_nutrient[n]["correct"] / sum(per_nutrient[n].values()), 3)
            for n in NUTRIENTS
            if per_nutrient[n]
        },
    }


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--show-errors", choices=["second", "first", "tuning"])
    args = parser.parse_args()
    os.environ["OMP_THREAD_LIMIT"] = "1"  # one Tesseract thread per worker, or they fight over the CPU
    CACHE.mkdir(parents=True, exist_ok=True)

    sets: dict[str, dict[str, dict[str, float]]] = {"second": {}, "first": {}, "tuning": {}}
    for row in read_jsonl(HERE / "checked_labels.jsonl"):
        sets[row["set"]][row["code"]] = row["values"]
    checked = sets["second"] | sets["first"] | sets["tuning"]
    crowd = {r["code"]: r["values"] for r in read_jsonl(HERE / "labels.jsonl") if r["split"] == "test"}
    jobs = [(code, variant) for variant in VARIANTS for code in checked]
    jobs += [(code, "PP-OCR, full pipeline") for code in crowd if code not in checked]
    started = time.time()
    found: dict[str, dict] = defaultdict(dict)
    with ProcessPoolExecutor(args.workers) as pool:
        for code, variant, values, review in pool.map(predict, jobs):
            found[variant][code] = (values, review)

    agreement = [
        close(n, crowd[code][n], value)
        for code, values in checked.items()
        for n, value in values.items()
        if n in crowd[code]
    ]
    full = "PP-OCR, full pipeline"
    report = {
        **{name: {v: score(labels, found[v]) for v in VARIANTS} for name, labels in sets.items()},
        "crowd_reference": score(crowd, found[full]),
        "crowd_values_that_match_the_photo": round(sum(agreement) / len(agreement), 4),
    }
    out = HERE / "results/label_reading.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    print(f"{time.time() - started:.0f} s")
    if args.show_errors:
        for code, truth in sets[args.show_errors].items():
            values, review = found[full][code]
            for n, t in truth.items():
                if n not in values or not close(n, values[n], t):
                    print(code, n, "printed", t, "read", values.get(n), "(flagged)" if n in review else "")


if __name__ == "__main__":
    main()
