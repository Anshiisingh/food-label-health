"""Measure the ingredient warnings on photos that were not used to write them.

    python eval/build_ingredient_photos.py --products ingredients.tsv
    python eval/build_ingredient_photos.py --products ingredients.tsv --count 60 --skip 240
    python eval/eval_ingredients.py

The answer key, `checked_ingredients.jsonl`, has two sets. The "first" set was used once as a fair
test (see results/ingredients-first-look.json) and then to fix what it had shown to be wrong. The
"second" set was transcribed after those fixes were frozen and before the output on it was seen, so
only its score is fair. `unsure` lists what could not be read by eye, which is left out.
Soaps and lists without any English are left out of both sets.
"""

from __future__ import annotations

import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
from run_eval import CachedEngine

from foodlabel.ingredients import Presence, find_additives, find_allergens, find_sugars, ingredient_list
from foodlabel.reader import read_ingredients

HERE = Path(__file__).parent
PHOTOS = HERE.parent / "data" / "ingredients"


def read(code: str) -> str:
    return read_ingredients(cv2.imread(str(PHOTOS / f"{code}.jpg")), CachedEngine("rapidocr"))


def score(rows: list[dict], texts: list[str]) -> dict:
    count: Counter[str] = Counter()
    missed, false_alarms = [], []
    for row, text in zip(rows, texts, strict=True):
        unsure = set(row.get("unsure", []))
        found = {f.allergen.value: f.presence for f in find_allergens(text)}
        for kind in ("contains", "may_contain"):
            for allergen in row[kind]:
                count[kind] += 1
                count[f"{kind}_warned"] += allergen in found
                count[f"{kind}_right_level"] += found.get(allergen) == kind
                if allergen not in found:
                    missed.append(f"{row['code']} {kind} {allergen}")
        printed = set(row["contains"] + row["may_contain"])
        for allergen, presence in found.items():
            if allergen not in printed | unsure:
                key = "possible_only" if presence is Presence.POSSIBLE else "false_alarms"
                count[key] += 1
                if key == "false_alarms":
                    false_alarms.append(f"{row['code']} {allergen}")
        count["packs_with_allergens"] += bool(printed)
        count["packs_fully_warned"] += bool(printed) and printed <= found.keys()
        for kind, seen in (
            ("additives", {a.code for a in find_additives(text)}),
            ("sugars", set(find_sugars(ingredient_list(text)))),
        ):
            truth = set(row[kind])
            count[kind] += len(truth)
            count[f"{kind}_found"] += len(truth & seen)
            count[f"{kind}_extra"] += len(seen - truth - unsure)
    return {"photos": len(rows), **count, "missed": missed, "false_alarm_list": false_alarms}


def main() -> None:
    rows = [json.loads(line) for line in (HERE / "checked_ingredients.jsonl").read_text().splitlines()]
    with ProcessPoolExecutor() as pool:
        texts = list(pool.map(read, [row["code"] for row in rows]))
    result = {}
    for name in ("first", "second"):
        chosen = [i for i, row in enumerate(rows) if row["set"] == name]
        result[name] = score([rows[i] for i in chosen], [texts[i] for i in chosen])
    print(json.dumps(result, indent=2))
    (HERE / "results" / "ingredients.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
