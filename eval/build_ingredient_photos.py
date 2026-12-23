"""Download photos of ingredient lists of Indian products from Open Food Facts' public AWS bucket.

The sample is random and seeded. A photo is kept when the Google Cloud Vision text published next to
it mentions ingredients, so the results are for photos in which an ingredient list is legible.

Usage: python eval/build_ingredient_photos.py --products ingredients.tsv --out data/ingredients
The first column of the file is the barcode of a product that has an ingredient photo.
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

from build_dataset import BUCKET, MAX_SIDE, SEED, fetch, folder, image_ids
from PIL import Image, ImageOps

LIST = re.compile(r"\bingredients?\b\W", re.I)


def find_photo(code: str) -> tuple[int, bytes] | None:
    """The photo with the longest text among those that show an ingredient list."""
    best: tuple[int, int] | None = None
    for image_id in image_ids(code)[:12]:
        raw = fetch(f"{BUCKET}/data/{folder(code)}/{image_id}.json.gz")
        if not raw:
            continue
        response = json.loads(gzip.decompress(raw)).get("responses", [{}])[0]
        text = response.get("fullTextAnnotation", {}).get("text", "")
        if LIST.search(text) and text.count(",") >= 2 and (best is None or len(text) > best[0]):
            best = (len(text), image_id)
    if best is None:
        return None
    photo = fetch(f"{BUCKET}/data/{folder(code)}/{best[1]}.jpg")
    return (best[1], photo) if photo else None


def save(code: str, out: Path) -> dict[str, str | int] | None:
    found = find_photo(code)
    if not found:
        return None
    try:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(found[1]))).convert("RGB")
    except OSError:
        return None
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    image.save(out / f"{code}.jpg", quality=90)
    return {"code": code, "image_id": found[0]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--products", required=True)
    parser.add_argument("--out", default="data/ingredients")
    parser.add_argument("--count", type=int, default=120)
    parser.add_argument("--skip", type=int, default=0, help="products to pass over; 240 gives the second test's photos")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with open(args.products, encoding="utf-8", newline="") as handle:
        rows = csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        codes = sorted({row[0] for row in rows if re.fullmatch(r"890\d{10}", row[0])})
    random.Random(SEED).shuffle(codes)
    tried = codes[args.skip : args.skip + 2 * args.count]
    with ThreadPoolExecutor(24) as pool:
        kept = [r for r in pool.map(lambda code: save(code, out), tried) if r]
    for record in kept[args.count :]:
        (out / f"{record['code']}.jpg").unlink()
    print(len(tried), "tried,", len(kept[: args.count]), "kept")
    (out / f"sample-{args.skip}.json").write_text(json.dumps(kept[: args.count]))


if __name__ == "__main__":
    main()
