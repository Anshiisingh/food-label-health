"""Train the model that estimates from the nutrition panel alone whether a food is ultra-processed.

Data: Open Food Facts products with a NOVA group. NOVA group 4 means "ultra-processed". Open Food
Facts derives the group from ingredient lists and categories, so the model learns to predict that
rule-based label from nutrition numbers; it is not a clinical judgement.

Products are split by brand, so no brand appears in both training and test data. Identical panels
are kept once.

Usage: python eval/train_processing_model.py --products products.parquet
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, f1_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import QuantileTransformer

from foodlabel.features import BASE, NAMES, make_features

COLUMNS = dict(
    zip(
        BASE,
        ("energy-kcal_100g", "fat_100g", "saturated-fat_100g", "trans-fat_100g", "carbohydrates_100g",
         "sugars_100g", "fiber_100g", "proteins_100g", "sodium_100g"),
        strict=True,
    )
)  # fmt: skip
MODEL_PATH = Path(__file__).parents[1] / "src/foodlabel/models/ultra_processed.joblib"
REPORT_PATH = Path(__file__).parent / "results/processing_model.json"
MAX_ROWS = 200_000


def load(path: str) -> pd.DataFrame:
    needed = ["code", "brands", "countries_tags", "nova_group", "data_quality_errors_tags", *COLUMNS.values()]
    frame = pd.read_parquet(path, columns=needed).rename(columns={v: k for k, v in COLUMNS.items()})
    frame["sodium_mg"] *= 1000
    core = ["energy_kcal", "fat_g", "carbohydrate_g", "protein_g"]
    grams = ["fat_g", "carbohydrate_g", "protein_g"]
    frame = frame[
        frame["nova_group"].notna()
        & frame[core].notna().all(axis=1)
        & frame["energy_kcal"].between(0, 910)
        & frame[grams].ge(0).all(axis=1)
        & (frame[grams].sum(axis=1) <= 101)
        & frame["brands"].fillna("").ne("")
        & frame["data_quality_errors_tags"].fillna("").eq("")
    ]
    frame = frame.drop_duplicates(subset=list(BASE))
    frame["brand"] = frame["brands"].str.split(",").str[0].str.strip().str.lower()
    frame["india"] = frame["countries_tags"].fillna("").str.contains("en:india")
    return frame


def bucket(brand: str) -> int:
    return int(hashlib.sha256(brand.encode()).hexdigest()[:8], 16) % 100


def metrics(truth: np.ndarray, probability: np.ndarray) -> dict[str, float | int]:
    return {
        "n": len(truth),
        "share_ultra_processed": round(float(truth.mean()), 4),
        "accuracy": round(float(((probability >= 0.5) == truth).mean()), 4),
        "f1": round(float(f1_score(truth, probability >= 0.5)), 4),
        "roc_auc": round(float(roc_auc_score(truth, probability)), 4),
        "average_precision": round(float(average_precision_score(truth, probability)), 4),
        "brier": round(float(brier_score_loss(truth, probability)), 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--products", required=True)
    args = parser.parse_args()

    frame = load(args.products)
    print("usable products:", len(frame), "from India:", int(frame["india"].sum()))
    buckets = frame["brand"].map({b: bucket(b) for b in frame["brand"].unique()})
    train, test = frame[buckets >= 20], frame[buckets < 20]
    train = train.sample(min(MAX_ROWS, len(train)), random_state=0)

    def xy(part: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        return make_features({n: part[n].to_numpy() for n in BASE}), (part["nova_group"] == 4).to_numpy()

    x_train, y_train = xy(train)
    x_test, y_test = xy(test)
    boosted = HistGradientBoostingClassifier(
        max_iter=250, learning_rate=0.12, max_leaf_nodes=48, min_samples_leaf=80,
        l2_regularization=1.0, early_stopping=True, validation_fraction=0.1, random_state=0,
    ).fit(x_train, y_train)  # fmt: skip
    linear = make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True),
        QuantileTransformer(output_distribution="normal", random_state=0),
        LogisticRegression(max_iter=500),
    ).fit(x_train, y_train)

    probability = boosted.predict_proba(x_test)[:, 1]
    india = test["india"].to_numpy()
    bins = np.clip((probability * 10).astype(int), 0, 9)
    report = {
        "train_rows": len(train),
        "majority_class": metrics(y_test, np.full(len(y_test), float(y_train.mean()))),
        "logistic_regression": metrics(y_test, linear.predict_proba(x_test)[:, 1]),
        "boosted_trees": metrics(y_test, probability),
        "boosted_trees_india": metrics(y_test[india], probability[india]),
        "calibration": [
            {
                "predicted": round(float(probability[bins == b].mean()), 3),
                "actual": round(float(y_test[bins == b].mean()), 3),
                "n": int((bins == b).sum()),
            }
            for b in range(10)
            if (bins == b).any()
        ],
    }
    REPORT_PATH.parent.mkdir(exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    MODEL_PATH.parent.mkdir(exist_ok=True)
    joblib.dump({"model": boosted, "features": NAMES, "sklearn": sklearn.__version__}, MODEL_PATH, compress=3)
    print("saved", MODEL_PATH, MODEL_PATH.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
