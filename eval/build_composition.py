"""Build the table with the lowest and highest nutrient content of common ingredients.

Food composition differs between crops, mills and dairies, and a pack only says "wheat flour". So each
ingredient gets a range that covers several foods in the Ciqual 2025 table of ANSES (France), widened a
little. Refined ingredients that Ciqual lacks have ranges set by hand below.

Usage: python eval/build_composition.py --ciqual ciqual_stats.csv
The file is Ciqual 2025 with one row per food and nutrient, as published at
https://github.com/openfoodfacts/recipe-estimator/tree/main/ciqual
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

OUT = Path(__file__).parents[1] / "src/foodlabel/data/composition.csv"
NUTRIENTS = {
    "proteins": "protein_g", "fat": "fat_g", "saturated-fat": "saturated_fat_g", "carbohydrates": "carbohydrate_g",
    "sugars": "sugars_g", "fiber": "fibre_g", "sodium": "sodium_mg", "water": "water_g",
}  # fmt: skip
NAMES = [*NUTRIENTS.values()]
WIDEN, WIDEN_LEAST = 0.1, 0.5  # a tenth of the value, and at least half a gram

CIQUAL = {
    "wheat flour": [9410, 9415, 9435, 9440, 9445, 9060, 9610, 9690],
    "wheat bran": [9621],
    "wheat germ": [9660],
    "rice": [9100, 9101, 9102, 9119, 9520, 9109],
    "maize": [9200, 9545],
    "oats": [9310, 9311, 9640],
    "barley": [9320, 9321, 9550],
    "millets": [9330, 9340, 9345, 9360, 9380, 9540, 9555, 9530, 9532],
    "starch": [4090, 9510],
    "pulses": [9580, 20504, 20515, 20516, 20530, 20535, 20585, 20586, 20501, 20525, 20518],
    "green peas": [20072, 20084, 20515],
    "soya": [20900, 20901],
    "potato": [4008, 4023, 4016, 4022],
    "almonds": [15000, 15041, 15042],
    "cashews": [15019, 15054, 15055],
    "pistachios": [15009, 15044],
    "walnuts": [15005],
    "hazelnuts": [15004, 15033, 15050],
    "peanuts": [15001, 15002, 15037, 15053, 15202],
    "coconut": [15006, 15007],
    "sesame": [15010, 15035, 15038, 15203],
    "seeds": [15011, 15028, 15034, 15045, 15047, 15052],
    "raisins": [13046],
    "dates": [13011],
    "dried fruit": [13001, 13013, 13046, 13111, 13118, 13178, 13089, 13051],
    "fruit": [13025, 13009, 13021, 13037, 13043, 13153, 13187, 2023, 13200, 13202],
    "fruit juice": [2004, 2012, 2014, 2016, 2070, 2074, 2077, 2028],
    "tomato": [20047, 20276, 20189, 2053],
    "onion": [20034, 20238, 20180],
    "garlic": [11000, 11023],
    "ginger": [11074, 11006],
    "spices": [11005, 11006, 11015, 11025, 11026, 11042, 11048, 11066, 11075, 11077, 11081, 11088, 11089, 11023, 11056],
    "herbs": [11024, 11029, 11032, 11035, 11094, 11003],
    "tamarind": [13080],
    "vinegar": [11018, 11090, 11220],
    "yeast": [11010, 11045, 11009],
    "vegetable oil": [16040, 16080, 16129, 17001, 17040, 17130, 17190, 17270, 17390, 17420, 17440, 17170],
    "cocoa butter": [16030],
    "butter": [16400, 16402, 16403, 16414],
    "ghee": [16401],
    "cocoa": [18100],
    "milk powder": [19021, 19044, 19054],
    "milk": [19041, 19042, 19050, 19051],
    "condensed milk": [19027],
    "cream": [19402, 19411, 19430, 19436],
    "cheese": [12100, 12300, 12310, 12726, 12736, 12115],
    "egg": [22000, 22001, 22002, 22013, 22004],
    "coffee": [18003, 18005],
    "tea": [18076],
}
# Lowest and highest value, in the order of NAMES: protein, fat, saturated fat, carbohydrate, sugars,
# fibre, sodium (mg), water. These are pure or refined, or vary more than the foods in Ciqual do.
BY_HAND: dict[str, tuple[tuple[float, float], ...]] = {
    "water": ((0, 0), (0, 0), (0, 0), (0, 0), (0, 0), (0, 0), (0, 40), (99, 100)),
    "sugar": ((0, 0.2), (0, 0.1), (0, 0), (97, 100), (97, 100), (0, 0), (0, 50), (0, 2)),
    "dextrose": ((0, 0.2), (0, 0.1), (0, 0), (90, 100), (88, 100), (0, 0), (0, 50), (0, 10)),
    "glucose syrup": ((0, 0.5), (0, 0.2), (0, 0), (70, 97), (5, 97), (0, 2), (0, 150), (3, 30)),
    "invert syrup": ((0, 0.5), (0, 0.2), (0, 0), (60, 85), (50, 85), (0, 1), (0, 150), (15, 40)),
    "honey": ((0, 1), (0, 0.3), (0, 0), (75, 85), (68, 85), (0, 1), (0, 40), (14, 21)),
    "jaggery": ((0, 2), (0, 0.6), (0, 0), (80, 98), (65, 97), (0, 1), (0, 100), (1, 10)),
    "maltodextrin": ((0, 0.5), (0, 0.3), (0, 0), (90, 98), (0, 20), (0, 5), (0, 200), (2, 8)),
    "malt extract": ((3, 13), (0, 2), (0, 0.5), (60, 92), (25, 80), (0, 6), (0, 300), (2, 25)),
    "polydextrose or fibre": ((0, 8), (0, 2), (0, 0.5), (0, 98), (0, 15), (30, 98), (0, 300), (2, 12)),
    "polyol": ((0, 0.2), (0, 0.2), (0, 0), (65, 100), (0, 3), (0, 1), (0, 50), (0, 32)),
    "glycerin": ((0, 0.2), (0, 0.2), (0, 0), (0, 100), (0, 0.5), (0, 0), (0, 50), (0, 20)),
    "salt": ((0, 0), (0, 0), (0, 0), (0, 0.5), (0, 0), (0, 0), (35000, 39400), (0, 5)),
    "wheat gluten": ((68, 85), (0.5, 8), (0, 2), (5, 22), (0, 3), (0, 6), (0, 300), (4, 11)),
    "protein concentrate": ((45, 95), (0, 12), (0, 7), (0, 40), (0, 25), (0, 20), (0, 1800), (2, 10)),
    "hydrolysed protein": ((15, 75), (0, 8), (0, 3), (0, 45), (0, 10), (0, 8), (0, 20000), (1, 10)),
    "whey powder": ((9, 15), (0, 2.5), (0, 1.6), (68, 83), (62, 83), (0, 0), (400, 1500), (2, 7)),
    "cocoa solids": ((8, 28), (8, 60), (4, 37), (8, 52), (0, 4), (12, 38), (0, 150), (1, 8)),
    "dark chocolate": ((3, 11), (20, 48), (11, 30), (25, 68), (15, 65), (3, 15), (0, 150), (0, 3)),
    "milk chocolate": ((3, 10), (22, 40), (12, 26), (48, 68), (42, 62), (0, 5), (30, 200), (0, 3)),
    "curd": ((2.5, 11), (0, 8), (0, 5.5), (2, 7), (1.5, 7), (0, 0.5), (20, 100), (75, 92)),
    "paneer or khoya": ((12, 26), (8, 35), (5, 23), (1, 28), (1, 28), (0, 0.5), (10, 700), (15, 62)),
    "fruit concentrate": ((0, 6), (0, 3), (0, 1), (15, 95), (12, 88), (0, 15), (0, 200), (3, 80)),
    "vegetables": ((0.3, 30), (0, 7), (0, 1.5), (1, 80), (0.3, 50), (0.5, 40), (0, 900), (2, 97)),
    "lemon": ((0, 1.5), (0, 0.8), (0, 0.2), (1, 12), (0.5, 4), (0, 3), (0, 40), (85, 95)),
    "mustard seed": ((20, 32), (26, 46), (1, 3), (10, 35), (0, 8), (7, 16), (0, 40), (4, 9)),
    "asafoetida": ((1, 12), (0, 3), (0, 1), (55, 82), (0, 10), (1, 12), (0, 200), (5, 18)),
    "soy sauce": ((3, 25), (0, 2), (0, 0.5), (3, 70), (0, 30), (0, 3), (3500, 18000), (2, 72)),
    "yeast extract": ((30, 75), (0, 6), (0, 1.5), (3, 35), (0, 4), (0, 25), (0, 16000), (2, 35)),
    "baking soda": ((0, 0), (0, 0), (0, 0), (0, 45), (0, 0), (0, 0), (0, 27500), (0, 8)),
    "monosodium glutamate": ((0, 100), (0, 0), (0, 0), (0, 5), (0, 0), (0, 0), (11000, 14000), (0, 12)),
    "sago": ((0, 1), (0, 0.5), (0, 0.2), (83, 92), (0, 1), (0, 2), (0, 40), (8, 15)),
    "lotus seeds": ((8, 20), (0.1, 3), (0, 0.6), (60, 80), (0, 5), (2, 16), (0, 250), (3, 15)),
}


def from_ciqual(foods: pd.DataFrame, codes: list[int]) -> list[tuple[float, float]]:
    ranges = []
    for source, name in NUTRIENTS.items():
        rows = foods[(foods["nutrient"] == source) & foods["alim_code"].isin(codes)]
        # A main component given as exactly 0 is a gap in the table, unless every food has none.
        some = rows["nom"] > 0
        if source in {"water", "carbohydrates"} and some.any():
            rows = rows[some]
        assert len(rows), (source, codes)
        low, high = rows[["min", "nom"]].min(axis=None), rows[["max", "nom"]].max(axis=None)
        scale = 1000 if source == "sodium" else 1
        low, high = low * scale, high * scale
        spare = 50 if source == "sodium" else WIDEN_LEAST if high > 0 else 0
        low, high = low - max(spare, WIDEN * low), high + max(spare, WIDEN * high)
        ranges.append((max(0.0, low), high if name == "sodium_mg" else min(100.0, high)))
    return ranges


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ciqual", required=True)
    foods = pd.read_csv(parser.parse_args().ciqual, encoding_errors="replace")
    rows = []
    for name in sorted({*CIQUAL, *BY_HAND}):
        by_hand = name in BY_HAND
        ranges = BY_HAND[name] if by_hand else from_ciqual(foods, CIQUAL[name])
        cells = {
            f"{n}_{end}": round(v, 2)
            for n, r in zip(NAMES, ranges, strict=True)
            for end, v in zip(("low", "high"), r, strict=True)
        }
        rows.append({"ingredient": name, "source": "set by hand" if by_hand else "Ciqual 2025", **cells})
    pd.DataFrame(rows).to_csv(OUT, index=False)
    print(len(rows), "ingredients")


if __name__ == "__main__":
    main()
