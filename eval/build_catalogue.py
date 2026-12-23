"""Build the small catalogue of Indian products used to suggest better-fitting alternatives.

Contributors sometimes enter per-serving numbers as per-100 g. Two checks remove most of those:
the panel must add up, and for dry foods its energy must be at least 60% of the category median.

Usage: python eval/build_catalogue.py --products products.parquet
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from foodlabel.reconcile import check

OUT = Path(__file__).parents[1] / "src/foodlabel/data/catalogue.csv"
CATEGORIES = {
    "Biscuits and cakes": "Biscuits and cakes",
    "Breakfast cereals": "Breakfast cereals",
    "Appetizers": "Chips and namkeen",
    "Salty and fatty products": "Chips and namkeen",
    "Bread": "Bread",
    "Chocolate products": "Chocolate",
    "Sweets": "Sweets and spreads",
    "Nuts": "Nuts and nut butters",
    "Dressings and sauces": "Sauces and dressings",
    "Milk and yogurt": "Milk and yogurt",
    "Cheese": "Cheese and paneer",
    "Ice cream": "Ice cream",
    "Sweetened beverages": "Soft drinks",
    "Artificially sweetened beverages": "Soft drinks",
    "Fruit juices": "Juices",
    "One-dish meals": "Ready meals",
}
DRY = {"Biscuits and cakes", "Breakfast cereals", "Chips and namkeen", "Bread", "Chocolate",
       "Sweets and spreads", "Nuts and nut butters"}  # fmt: skip
COLUMNS = {
    "energy-kcal_100g": "energy_kcal", "fat_100g": "fat_g", "saturated-fat_100g": "saturated_fat_g",
    "trans-fat_100g": "trans_fat_g", "carbohydrates_100g": "carbohydrate_g", "sugars_100g": "sugars_g",
    "added-sugars_100g": "added_sugars_g", "fiber_100g": "fibre_g", "proteins_100g": "protein_g",
    "sodium_100g": "sodium_mg",
}  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--products", required=True)
    args = parser.parse_args()
    frame = pd.read_parquet(args.products).rename(columns=COLUMNS)
    frame["sodium_mg"] *= 1000
    needed = ["energy_kcal", "fat_g", "saturated_fat_g", "carbohydrate_g", "sugars_g", "protein_g", "sodium_mg"]
    frame["category"] = frame["pnns_groups_2"].map(CATEGORIES)
    frame = frame[
        frame["code"].str.fullmatch(r"890\d{10}")
        & frame["category"].notna()
        & frame[needed].notna().all(axis=1)
        & frame["product_name"].fillna("").str.len().between(4, 80)
        & frame["brands"].notna()
        & frame["data_quality_errors_tags"].isna()
    ]
    nutrients = list(COLUMNS.values())
    adds_up = [
        not check({n: float(v) for n, v in zip(nutrients, row, strict=True) if pd.notna(v)})[0]
        for row in frame[nutrients].itertuples(index=False)
    ]
    frame = frame[adds_up]
    median = frame.groupby("category")["energy_kcal"].transform("median")
    frame = frame[~frame["category"].isin(DRY) | (frame["energy_kcal"] >= 0.6 * median)]
    frame["brand"] = frame["brands"].str.split(",").str[0].str.strip()
    frame["name"] = frame["product_name"].str.strip()
    frame = frame.sort_values("unique_scans_n", ascending=False, na_position="last")
    frame = frame.drop_duplicates(["name", "brand"]).sort_values("code")
    OUT.parent.mkdir(exist_ok=True)
    frame[["code", "name", "brand", "category", *nutrients]].round(3).to_csv(OUT, index=False)
    print(frame["category"].value_counts().to_string(), "\ntotal", len(frame))


if __name__ == "__main__":
    main()
