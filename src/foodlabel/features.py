"""Turn a nutrition panel into model features. Shared by training and serving."""

from __future__ import annotations

import math

import numpy as np

BASE = (
    "energy_kcal", "fat_g", "saturated_fat_g", "trans_fat_g", "carbohydrate_g",
    "sugars_g", "fibre_g", "protein_g", "sodium_mg",
)  # fmt: skip
RATIOS = ("sugar_share_of_carbohydrate", "saturated_share_of_fat", "fat_share_of_energy",
          "protein_share_of_energy", "unlisted_grams")  # fmt: skip
NAMES = (*BASE, *RATIOS)


def make_features(columns: dict[str, np.ndarray]) -> np.ndarray:
    """Rows of features from columns of per-100 values. Missing values stay NaN."""
    get = {name: np.asarray(columns[name], dtype=float) for name in BASE}

    def share(part: np.ndarray, whole: np.ndarray) -> np.ndarray:
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(whole > 0.5, np.clip(part / whole, 0, 1.5), np.nan)

    macros = get["fat_g"] + get["carbohydrate_g"] + get["protein_g"]
    ratios = (
        share(get["sugars_g"], get["carbohydrate_g"]),
        share(get["saturated_fat_g"], get["fat_g"]),
        share(9 * get["fat_g"], get["energy_kcal"]),
        share(4 * get["protein_g"], get["energy_kcal"]),
        100 - macros,
    )
    return np.column_stack([*(get[n] for n in BASE), *ratios])


def from_panel(values: dict[str, float]) -> np.ndarray:
    return make_features({n: np.array([values.get(n, math.nan)]) for n in BASE})
