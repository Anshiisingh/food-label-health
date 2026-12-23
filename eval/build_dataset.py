"""Build the label-photo evaluation set from Open Food Facts' public AWS buckets.

Picks a random, seeded sample of Indian products (barcode prefix 890) that have crowd-entered
nutrition values, finds which of each product's photos shows the nutrition table, and downloads it.

The photo is chosen with the Google Cloud Vision text that Open Food Facts publishes next to every
image: it must mention energy, protein and carbohydrate. That means labels too damaged for any
OCR never enter the set, so accuracy here is accuracy *given a legible photo of the table*.

Usage: python eval/build_dataset.py --products products.parquet --out data/labels
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import random
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from PIL import Image, ImageOps

BUCKET = "https://openfoodfacts-images.s3.eu-west-3.amazonaws.com"
SEED = 20261223
MAX_SIDE = 4000
VALUES = {
    "energy_kcal": "energy-kcal_100g",
    "fat_g": "fat_100g",
    "saturated_fat_g": "saturated-fat_100g",
    "trans_fat_g": "trans-fat_100g",
    "carbohydrate_g": "carbohydrates_100g",
    "sugars_g": "sugars_100g",
    "added_sugars_g": "added-sugars_100g",
    "fibre_g": "fiber_100g",
    "protein_g": "proteins_100g",
    "sodium_mg": "sodium_100g",
}
NEEDED = (re.compile(r"energy|calorie", re.I), re.compile(r"protein", re.I), re.compile(r"carbo", re.I))


def folder(code: str) -> str:
    return f"{code[:3]}/{code[3:6]}/{code[6:9]}/{code[9:]}"


def fetch(url: str) -> bytes | None:
    for _ in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError:
            return None
        except OSError:
            continue
    return None


def image_ids(code: str) -> list[int]:
    listing = fetch(f"{BUCKET}/?list-type=2&prefix=data/{folder(code)}/") or b""
    return sorted(int(n) for n in re.findall(rb"/(\d+)\.json\.gz</Key>", listing))


def find_nutrition_photo(code: str) -> tuple[int, bytes] | None:
    """Return (image id, jpeg bytes) of the photo that best shows the nutrition table."""
    best: tuple[int, int] | None = None
    for image_id in image_ids(code)[:12]:
        raw = fetch(f"{BUCKET}/data/{folder(code)}/{image_id}.json.gz")
        if not raw:
            continue
        response = json.loads(gzip.decompress(raw)).get("responses", [{}])[0]
        text = response.get("fullTextAnnotation", {}).get("text", "")
        if not all(p.search(text) for p in NEEDED):
            continue
        # Prefer the photo where the table fills more of the text: more digits.
        digits = sum(ch.isdigit() for ch in text)
        if best is None or digits > best[0]:
            best = (digits, image_id)
    if best is None:
        return None
    photo = fetch(f"{BUCKET}/data/{folder(code)}/{best[1]}.jpg")
    return (best[1], photo) if photo else None


def one(row: dict, out: Path) -> dict | None:
    code = row["code"]
    found = find_nutrition_photo(code)
    if not found:
        return None
    image_id, photo = found
    try:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(photo))).convert("RGB")
    except OSError:
        return None
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    image.save(out / f"{code}.jpg", quality=90)
    truth = {}
    for name, column in VALUES.items():
        value = row.get(column)
        if value is not None and pd.notna(value):
            truth[name] = round(value * 1000, 2) if name == "sodium_mg" else round(value, 3)
    return {"code": code, "image_id": image_id, "name": row["product_name"], "values": truth}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--products", required=True)
    parser.add_argument("--out", default="data/labels")
    parser.add_argument("--dev", type=int, default=100)
    parser.add_argument("--test", type=int, default=200)
    args = parser.parse_args()

    products = pd.read_parquet(args.products)
    core = ["energy-kcal_100g", "proteins_100g", "carbohydrates_100g", "fat_100g"]
    mask = (
        products["code"].str.fullmatch(r"890\d{10}")
        & products["image_nutrition_url"].notna()
        & products[core].notna().all(axis=1)
    )
    rows = products[mask].sort_values("code").to_dict("records")
    random.Random(SEED).shuffle(rows)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    wanted = args.dev + args.test
    kept: list[dict] = []
    with ThreadPoolExecutor(24) as pool:
        for start in range(0, len(rows), 150):
            kept += [r for r in pool.map(lambda r: one(r, out), rows[start : start + 150]) if r]
            print(f"tried {start + 150}, kept {len(kept)}", flush=True)
            if len(kept) >= wanted:
                break
    for i, record in enumerate(kept[:wanted]):
        record["split"] = "dev" if i < args.dev else "test"
    for record in kept[wanted:]:
        (out / f"{record['code']}.jpg").unlink()
    with open(Path(__file__).parent / "labels.jsonl", "w") as handle:
        for record in kept[:wanted]:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
