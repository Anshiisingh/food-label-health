"""Test the ingredient ranges on packs that print real percentages.

Many Indian packs print the percentage of some ingredients. The test hides one printed percentage at
a time, works out the range from the rest of the pack, and checks whether the hidden number is inside.

The packs are Indian products in Open Food Facts, with text and numbers typed in or read by
volunteers. Brands are split by a hash of their name: 60% were used to build the method and the other
40% are the test.

Usage: python eval/eval_amounts.py --products india.tsv [--part test]
india.tsv is the Open Food Facts CSV export (tab-separated), cut down to barcodes that start with 890.
"""

from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import itertools
import json
from collections.abc import Iterator
from pathlib import Path

import pandas as pd

from foodlabel.amounts import Recipe, fit
from foodlabel.recipe import Ingredient, parse_ingredients
from foodlabel.reconcile import check

OUT = Path(__file__).parent / "results/ingredient_amounts.json"
COLUMNS = {
    "energy-kcal_100g": "energy_kcal", "fat_100g": "fat_g", "saturated-fat_100g": "saturated_fat_g",
    "carbohydrates_100g": "carbohydrate_g", "sugars_100g": "sugars_g", "added-sugars_100g": "added_sugars_g",
    "fiber_100g": "fibre_g", "proteins_100g": "protein_g", "sodium_100g": "sodium_mg",
}  # fmt: skip
NEEDED = ["energy-kcal_100g", "fat_100g", "carbohydrates_100g", "proteins_100g"]
TEST_FROM = 60  # brands with a hash from here up are the test
ROUNDING = 0.5


def bucket(brands: str) -> int:
    first = brands.split(",")[0].strip().lower()
    return int(hashlib.sha256(first.encode()).hexdigest(), 16) % 100


def packs(path: str, part: str, skipped: dict[str, int]) -> Iterator[tuple[str, list[Ingredient], dict[str, float]]]:
    frame = pd.read_csv(path, sep="\t", quoting=csv.QUOTE_NONE, dtype={"code": str}, low_memory=False)
    text = frame["ingredients_text"].fillna("")
    frame = frame[(text.str.count(",") >= 2) & text.str.contains(r"\d\s*%") & frame["brands"].notna()]
    frame = frame[frame[NEEDED].notna().all(axis=1)]
    hashes = frame["brands"].map(bucket)
    frame = frame[(hashes >= TEST_FROM) if part == "test" else (hashes < TEST_FROM)]
    for _, row in frame.drop_duplicates("ingredients_text").iterrows():
        nutrition = {name: float(row[column]) for column, name in COLUMNS.items() if pd.notna(row[column])}
        if "sodium_mg" in nutrition:
            nutrition["sodium_mg"] *= 1000
        words = str(row["ingredients_text"])
        items = parse_ingredients(words)
        printed = [item.percent for item in items if item.percent]
        if sum(char.isascii() for char in words) < 0.95 * len(words) or len(items) < 3 or not printed:
            continue
        reason = None
        if check(nutrition)[0] or nutrition["energy_kcal"] <= 0:
            reason = "nutrition values do not add up"
        elif sum(printed) > 101:
            reason = "printed percentages add up to more than 100"
        elif any(b > a + ROUNDING for a, b in itertools.pairwise(printed)):
            reason = "printed percentages are not in descending order"
        if reason:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        yield row["code"], items, nutrition


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--products", required=True)
    parser.add_argument("--part", choices=("build", "test"), default="test")
    args = parser.parse_args()
    skipped: dict[str, int] = {}
    rows = []
    for code, items, nutrition in packs(args.products, args.part, skipped):
        for position, item in enumerate(items):
            if not item.percent:
                continue
            hidden = copy.deepcopy(items)
            hidden[position].percent = None
            found = fit(hidden, nutrition)
            by_order = Recipe(hidden)
            row = {"code": code, "true": item.percent, "nutrition": bool(found and found[1])}
            for name, recipe in (("full", found[0] if found else None), ("order", by_order if by_order.fits else None)):
                if recipe:
                    row[f"{name}_low"], row[f"{name}_high"] = recipe.together([position])
            rows.append(row)
    frame = pd.DataFrame(rows)
    result = {
        "part": args.part,
        "packs": int(frame["code"].nunique()),
        "hidden_percentages": len(frame),
        "skipped": skipped,
    }
    for name in ("order", "full"):
        some = frame[frame[f"{name}_low"].notna()]
        low, high = some[f"{name}_low"], some[f"{name}_high"]
        inside = (low - ROUNDING <= some["true"]) & (some["true"] <= high + ROUNDING)
        result["order of the list only" if name == "order" else "order and nutrition"] = {
            "answered": round(len(some) / len(frame), 3),
            "inside_the_range": round(float(inside.mean()), 3),
            "median_width": round(float((high - low).median()), 1),
            "at_most_10_points_wide": round(float((high - low <= 10).mean()), 3),
        }
    result["nutrition_used"] = round(float(frame["nutrition"].mean()), 3)
    print(json.dumps(result, indent=2))
    if args.part == "test":
        OUT.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
