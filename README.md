# Food label health

Take a photo of a food pack. The app reads the nutrition table and the ingredients, and tells you whether the food suits **you**, given your age, health conditions, allergies and goal. It links the source of each limit it uses.

> **This is a rebuild.** I first made this project earlier and lost the code when I changed laptops. This repository is a fresh implementation of the same idea, so the commit dates are from the rebuild.

![The app after checking a sachet of chocolate syrup for a person with diabetes and allergies to wheat and tree nuts](docs/app.png)

## What it does

1. **Reads the label.** OCR with PP-OCR models, then a second, closer look at the table with better lighting and larger text.
2. **Checks the numbers against each other.** Energy should be close to 4 × protein + 4 × carbohydrate + 9 × fat, and sugar cannot exceed carbohydrate. This helps choose between possible readings and marks doubtful ones for you to check.
3. **Works out your daily limits** from age, sex, height, weight, activity, four health conditions (diabetes, high blood pressure, high cholesterol, kidney disease) and your goal (stay healthy, lose weight, build muscle).
4. **Gives a verdict with reasons**, a largest sensible portion, and better products of the same kind from 2,338 Indian products stored in MySQL.
5. **Checks the ingredients** for 14 allergens, including "may contain" lines and Indian names such as maida, khoya and til. It also lists the names that sugar hides behind and explains additive codes such as INS 211.
6. **Estimates whether the food is ultra-processed** with a machine learning model trained on Open Food Facts.

The verdict itself uses published limits and plain arithmetic, not machine learning, so every reason can be traced.

## Results

All numbers come from the scripts in [`eval/`](eval) and are saved in [`eval/results/`](eval/results).

### Reading labels

Measured on 44 photos of real Indian packs (369 printed values). The photos were taken by Open Food Facts volunteers, with the glare, folds and tilt that brings. The answer key was transcribed from the photos **after** the parser was frozen and before its output on them was seen.

| Method | Correct | Wrong | Not found | Labels with every value right |
|---|---|---|---|---|
| Tesseract, one pass | 8.9% | 8.1% | 82.9% | 5% |
| Tesseract, full pipeline | 10.6% | 10.8% | 78.6% | 2% |
| PP-OCR, one pass | 80.8% | 9.2% | 10.0% | 52% |
| PP-OCR + consistency search | 82.7% | 7.9% | 9.5% | 55% |
| PP-OCR + second look | 82.9% | 10.6% | 6.5% | 57% |
| **PP-OCR, full pipeline** | **85.6%** | **7.6%** | **6.8%** | **57%** |

The first version often read the "per serving" column as if it were "per 100 g". The app now tells the two columns apart by their ratio, which is the same for every nutrient. On these 44 labels the first version gets 83.2% right and 10.0% wrong.

What these numbers do not hide:

- **About one value in 13 is wrong, and only 46% of the wrong ones get marked for checking.** That is why the app asks you to compare the values with the pack.
- The per-serving mix-up is rarer but not gone. It was left on 2 of the 44 labels, where the serving size could not be read. When the photo does not show what the numbers are per, the app asks you to choose, but it does not always notice.
- 44 labels is a small test. One badly read label moves the result by about two points.
- The answer key was transcribed from the photos by an AI vision model, and no person has double-checked it. Mistakes in it are possible.
- 96 other labels were each used once as a fair test (the last 36 scored 82.4%) and then to improve the parser. They now score 87.8% and 85.1%, which is not a fair estimate.
- Tesseract ran with default settings and a 15-second limit per photo. It could do better with tuning.

Against the values typed in by volunteers for 200 labels the score is 70.7%. That understates it: on the labels I could compare, the typed-in values matched the photo only 86% of the time.

### Finding allergens in the ingredients

Measured on 58 other photos, in the same way: the answer key was transcribed after the rules were frozen. It comes from the same AI vision model and has the same caveat.

| Printed on the pack | Found |
|---|---|
| Allergens the food **contains** | 88 of 90 (98%) |
| Allergens it **may contain** | 21 of 26 (81%) |
| Packs where every allergen was found | 40 of 44 (91%) |
| Additive codes | 132 of 157 (84%) |
| Kinds of sugar | 43 of 61 (70%) |

- **It missed at least one allergen on 4 of 44 packs.** Do not rely on it for an allergy. The app never says that a food is safe. When it finds nothing, it says that this proves nothing.
- The misses come from lines that OCR skipped: small, curved, blurred or hidden in a fold.
- It gave 2 false alarms in 58 photos, and 3 warnings that something is *possibly* made from an allergen. It leans towards warning too often on purpose.
- An earlier version was tested on 59 other photos and found 49 of 55 and 28 of 35. Reading each photo again in enlarged parts fixed most of that.
- Lists that were not in English and packs of soap were left out.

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

To repeat the measurements: `pip install -e ".[eval]"`, install Tesseract, then run `python eval/build_dataset.py` (downloads the photos) and `python eval/run_eval.py`. The top of `eval/eval_ingredients.py` has the commands for the ingredient test.

## API

| Request | Purpose |
|---|---|
| `POST /api/labels` | Photo in, nutrition values out |
| `POST /api/ingredients` | Photo in, text of the ingredient list out |
| `POST /api/ingredients/check` | Ingredient text and allergies in, warnings out |
| `POST /api/advice` | Values and a profile in, advice out |
| `POST /api/profiles` | Save a profile |
| `GET`, `PUT`, `DELETE /api/profiles/{id}` | Read, change or delete it, with its history |
| `GET /api/profiles/{id}/scans` | Foods checked with this profile |

## Limits

- This is general guidance for adults, **not medical advice**. It does not cover children, pregnancy or medicines. No dietitian has reviewed the rules.
- **The allergy check misses things.** Always read the pack yourself.
- It reads labels and ingredients printed in English.
- There are no accounts. A saved profile is protected only by its random id, so add authentication before putting this on the public internet. Photos are never stored.

[How it works](docs/how-it-works.md) explains the design and the choices behind it.

## Sources and licences

- Code: [MIT](LICENSE).
- Product data (`src/foodlabel/data/catalogue.csv`, `eval/labels.jsonl`) and the data behind the model: © [Open Food Facts](https://world.openfoodfacts.org) contributors, [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/).
- Sample photo (`src/foodlabel/static/sample.jpg`, [product 8901262220552](https://world.openfoodfacts.org/product/8901262220552)) and the photo in the screenshot ([product 8901071732857](https://world.openfoodfacts.org/product/8901071732857)): Open Food Facts contributors, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). Product names and packaging belong to their owners.
- OCR: PP-OCR models from [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR), run through [RapidOCR](https://github.com/RapidAI/RapidOCR) (both Apache 2.0).
- Health limits: WHO, UK Department of Health, American Heart Association, American Diabetes Association, KDIGO and ICMR-NIN. Links are in [`advice.py`](src/foodlabel/advice.py).
- Allergens, sweeteners, colours and phosphates: FSSAI, WHO, UK government, National Kidney Foundation and Harvard T.H. Chan School of Public Health. Links are in [`ingredients.py`](src/foodlabel/ingredients.py).
