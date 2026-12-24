"""How many front-of-pack claims are found on photos, and how many of the found ones are really there.

    python eval/build_front_photos.py --products products.tsv --out data/fronts --count 60 --skip 4000
    python eval/eval_claims.py --photos data/fronts --round 2

The answer key lists only the kinds of claim that the checker knows about. Round 1 (64 photos, --skip 2000)
was the first test; reading was improved after it, so round 2 used photos that had not been looked at.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from foodlabel import imaging
from foodlabel.claims import Pack, check_claims
from foodlabel.ocr import RapidEngine
from foodlabel.reader import read_front

HERE = Path(__file__).parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--photos", type=Path, required=True)
    parser.add_argument("--round", type=int, default=2, choices=(1, 2))
    parser.add_argument("--out", type=Path, default=HERE / "results" / "claims.json")
    args = parser.parse_args()

    engine = RapidEngine()
    # Reading a claim does not depend on the back of the pack, so any list will do.
    pack = Pack.of("", [], {})
    hits = misses = extras = fully = with_claims = 0
    missed: Counter[str] = Counter()
    rows = []
    for line in (HERE / "checked_claims.jsonl").read_text().splitlines():
        key = json.loads(line)
        if key["round"] != args.round:
            continue
        text = read_front(imaging.load((args.photos / f"{key['code']}.jpg").read_bytes()), engine)
        found = {claim.kind for claim in check_claims(text, pack)}
        wanted = set(key["claims"])
        hits += len(found & wanted)
        misses += len(wanted - found)
        extras += len(found - wanted)
        with_claims += bool(wanted)
        fully += bool(wanted) and found == wanted
        missed.update(wanted - found)
        rows.append({"code": key["code"], "missed": sorted(wanted - found), "extra": sorted(found - wanted)})
    result = {
        "photos": len(rows),
        "photos_with_claims": with_claims,
        "claims": hits + misses,
        "found": hits,
        "found_but_not_there": extras,
        "photos_fully_right": fully,
        "most_missed": dict(missed.most_common(6)),
        "details": [row for row in rows if row["missed"] or row["extra"]],
    }
    saved = json.loads(args.out.read_text()) if args.out.exists() else {}
    saved[f"round_{args.round}"] = result
    args.out.write_text(json.dumps(saved, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
