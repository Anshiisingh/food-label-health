# Food label health

Take a photo of the nutrition table on a food pack. The app reads the numbers and tells you whether the food suits **you**, given your age, health conditions and goal, and links the source of each limit it uses.

> **This is a rebuild.** I first made this project earlier and lost the code when I changed laptops. This repository is a fresh implementation of the same idea, so the commit dates are from the rebuild.

![The app after checking a pack of biscuits for a person with diabetes and high blood pressure](docs/app.png)

## What it does

1. **Reads the label.** OCR with PP-OCR models, then a second, closer look at the table with better lighting and larger text.
2. **Checks the numbers against each other.** Energy should be close to 4 × protein + 4 × carbohydrate + 9 × fat, and sugar cannot exceed carbohydrate. This helps choose between possible readings and marks doubtful ones for you to check.
3. **Works out your daily limits** from age, sex, height, weight, activity, four health conditions (diabetes, high blood pressure, high cholesterol, kidney disease) and your goal (stay healthy, lose weight, build muscle).
4. **Gives a verdict with reasons**, a largest sensible portion, and better products of the same kind from 2,338 Indian products stored in MySQL.
5. **Estimates whether the food is ultra-processed** with a machine learning model trained on Open Food Facts.

The verdict itself uses published limits and plain arithmetic, not machine learning, so every reason can be traced.

## Results

All numbers come from the scripts in [`eval/`](eval) and are saved in [`eval/results/`](eval/results).

### Reading labels

Measured on 36 photos of real Indian packs (289 printed values). The photos were taken by Open Food Facts volunteers, with the glare, folds and tilt that brings. The answer key was transcribed from the photos **after** the parser was frozen.

| Method | Correct | Wrong | Not found | Labels with every value right |
|---|---|---|---|---|
| Tesseract, one pass | 12.5% | 15.9% | 71.6% | 0% |
| Tesseract, full pipeline | 15.9% | 16.6% | 67.5% | 3% |
| PP-OCR, one pass | 75.4% | 15.9% | 8.7% | 58% |
| PP-OCR + consistency search | 78.9% | 13.5% | 7.6% | 64% |
| PP-OCR + second look | 80.6% | 13.2% | 6.2% | 67% |
| **PP-OCR, full pipeline** | **82.4%** | **12.5%** | **5.2%** | **69%** |

What these numbers do not hide:

- **About one value in eight is wrong, and only 31% of the wrong ones get marked for checking.** The usual mistake is reading the "per serving" column instead of "per 100 g". Those numbers agree with each other, so the arithmetic check cannot catch it. That is why the app asks you to compare the values with the pack.
- 36 labels is a small test. One badly read label moves the result by about three points.
- The answer key was transcribed from the photos by an AI vision model, and no person has double-checked it. Mistakes in it are possible.
- On 60 other labels the pipeline first scored 79.3%, and there the consistency search added nothing on top of the second look. Their errors were then used to improve the parser, so the 86.9% they show now is not a fair estimate.
- Tesseract ran with default settings and a 15-second limit per photo. It could do better with tuning.

Against the values typed in by volunteers for 200 labels the score is 69.3%. That understates it: on the labels I could compare, the typed-in values matched the photo only 86% of the time.

### Ultra-processed food model

Tested on 127,508 products from brands that were not in training.

| Model | Accuracy | F1 | ROC AUC |
|---|---|---|---|
| Always say "ultra-processed" | 68.0% | 0.809 | 0.500 |
| Logistic regression | 72.3% | 0.818 | 0.731 |
| **Gradient boosted trees** | **81.4%** | **0.869** | **0.867** |
| Gradient boosted trees, Indian products only (1,068) | 73.1% | 0.793 | 0.815 |

It is weaker on Indian products. The training labels (NOVA groups) are themselves computed by Open Food Facts from ingredient lists, so this measures agreement with that system. The app shows the estimate as a note and does not use it in the verdict.

## Run it

With Docker:

```bash
cp .env.example .env      # then change the passwords
docker compose up --build
```

Open http://localhost:8000. The API documentation is at http://localhost:8000/docs.

Without Docker you need Python 3.12 and a MySQL 8 database:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
export FOODLABEL_DATABASE_URL="mysql+pymysql://USER:PASSWORD@localhost:3306/foodlabel?charset=utf8mb4"
alembic upgrade head
uvicorn --factory foodlabel.api:create_app
```

## Test it

```bash
pytest                     # uses SQLite
FOODLABEL_TEST_DATABASE_URL="mysql+pymysql://..." pytest tests/test_api.py   # erases the tables in that database
ruff check . && mypy
```

The tests include one that sends a real photo through the real OCR models and the API, and property-based tests, such as "eating more never improves the verdict".

To repeat the measurements: `pip install -e ".[eval]"`, install Tesseract, then run `python eval/build_dataset.py` (downloads the photos) and `python eval/run_eval.py`.

## API

| Request | Purpose |
|---|---|
| `POST /api/labels` | Photo in, nutrition values out |
| `POST /api/advice` | Values and a profile in, advice out |
| `POST /api/profiles` | Save a profile |
| `GET`, `PUT`, `DELETE /api/profiles/{id}` | Read, change or delete it, with its history |
| `GET /api/profiles/{id}/scans` | Foods checked with this profile |

## Limits

- This is general guidance for adults, **not medical advice**. It does not cover children, pregnancy, allergies or medicines. No dietitian has reviewed the rules.
- It reads labels printed in English.
- There are no accounts. A saved profile is protected only by its random id, so add authentication before putting this on the public internet. Photos are never stored.

[How it works](docs/how-it-works.md) explains the design and the choices behind it.

## Sources and licences

- Code: [MIT](LICENSE).
- Product data (`src/foodlabel/data/catalogue.csv`, `eval/labels.jsonl`) and the data behind the model: © [Open Food Facts](https://world.openfoodfacts.org) contributors, [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/).
- Sample photo (`src/foodlabel/static/sample.jpg`, also in the screenshot): Open Food Facts contributors, [product 8901262220552](https://world.openfoodfacts.org/product/8901262220552), [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). Product names and packaging belong to their owners.
- OCR: PP-OCR models from [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR), run through [RapidOCR](https://github.com/RapidAI/RapidOCR) (both Apache 2.0).
- Health limits: WHO, UK Department of Health, American Heart Association, American Diabetes Association, KDIGO and ICMR-NIN. Links are in [`advice.py`](src/foodlabel/advice.py).
