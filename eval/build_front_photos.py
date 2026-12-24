"""Download photos of the front of Indian packs from Open Food Facts' public AWS bucket.

The bucket does not say which photo shows the front. A photo is kept when the Google Cloud Vision text
published next to it has a word that claims use ("no added", "high", "made with" ...) and does not look like
the back of a pack. The products are a seeded random sample of those with typed-in ingredients and
nutrition, so that the verdicts can be checked too.

Usage: python eval/build_front_photos.py --products india.tsv --out data/fronts --count 60 [--skip 0]
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import random
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from build_dataset import BUCKET, MAX_SIDE, SEED, fetch, folder, image_ids
from PIL import Image, ImageOps

CLAIM_WORDS = re.compile(
    r"\b(?:no|zero|0\s*%|without|high|rich|source|low|free|made\s+with|with\s+real|goodness|100\s*%|multi\s*-?grain|whole)\b",
    re.I,
)
BACK = re.compile(
    r"\bingredients?\b|\bnutrition(?:al)?\s+(?:info|facts)|\bper\s+100\s*g|\bmarketed\s+by|\bmfd|\blic\.?\s*no", re.I
)


def find_front(code: str) -> tuple[int, bytes] | None:
    for image_id in image_ids(code)[:8]:
        raw = fetch(f"{BUCKET}/data/{folder(code)}/{image_id}.json.gz")
        if not raw:
            continue
        response = json.loads(gzip.decompress(raw)).get("responses", [{}])[0]
        text = response.get("fullTextAnnotation", {}).get("text", "")
        if CLAIM_WORDS.search(text) and not BACK.search(text) and len(text) > 25:
            photo = fetch(f"{BUCKET}/data/{folder(code)}/{image_id}.jpg")
            return (image_id, photo) if photo else None
    return None


def save(code: str, out: Path) -> str | None:
    found = find_front(code)
    if not found:
        return None
    try:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(found[1]))).convert("RGB")
    except OSError:
        return None
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    image.save(out / f"{code}.jpg", quality=90)
    return code


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--products", required=True)
    parser.add_argument("--out", default="data/fronts")
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--skip", type=int, default=0)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    frame = pd.read_csv(args.products, sep="\t", quoting=csv.QUOTE_NONE, dtype={"code": str}, low_memory=False)
    full = frame["ingredients_text"].fillna("").str.count(",") >= 2
    codes = sorted(frame[full & frame["energy-kcal_100g"].notna() & frame["proteins_100g"].notna()]["code"])
    random.Random(SEED + 1).shuffle(codes)
    tried = codes[args.skip : args.skip + 5 * args.count]
    with ThreadPoolExecutor(24) as pool:
        kept = [code for code in pool.map(lambda code: save(code, out), tried) if code]
    for code in kept[args.count :]:
        (out / f"{code}.jpg").unlink()
    (out / f"sample-{args.skip}.json").write_text(json.dumps(kept[: args.count]))
    print(len(tried), "tried,", len(kept), "found,", len(kept[: args.count]), "kept")


if __name__ == "__main__":
    main()
