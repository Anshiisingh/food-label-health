"""Estimate from the nutrition panel whether a food is ultra-processed (NOVA group 4)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import joblib

from .features import NAMES, from_panel

MODEL_PATH = Path(__file__).parent / "models/ultra_processed.joblib"
NEEDED = ("energy_kcal", "fat_g", "carbohydrate_g", "protein_g")


@lru_cache(maxsize=1)
def _load() -> object:
    # joblib runs code on load, so only ever load the file that ships with this package.
    bundle = joblib.load(MODEL_PATH)
    if bundle["features"] != NAMES:
        raise RuntimeError("The model was trained on different features. Run eval/train_processing_model.py.")
    return bundle["model"]


def ultra_processed_probability(values: dict[str, float]) -> float | None:
    """Probability, or None when the panel lacks the four main numbers."""
    if any(n not in values for n in NEEDED):
        return None
    return float(_load().predict_proba(from_panel(values))[0, 1])  # type: ignore[attr-defined]
