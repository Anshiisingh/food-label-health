# Food label health

Take a photo of a food pack. The app reads the nutrition table and the ingredients, and tells you whether the food suits **you**, given your age, health conditions, allergies and goal. It also compares the claims on the front of the pack with what the back says. It links the source of each limit it uses.

> **This is a rebuild.** I first made this project earlier and lost the code when I changed laptops. This repository is a fresh implementation of the same idea, so the commit dates are from the rebuild.

![The app after checking a pack of oat cookies for a person with diabetes and a tree nut allergy](docs/app.png)

## What it does

1. **Reads the label.** OCR with PP-OCR models, then a second, closer look at the table with better lighting and larger text.
2. **Checks the numbers against each other.** Energy should be close to 4 × protein + 4 × carbohydrate + 9 × fat, and sugar cannot exceed carbohydrate. This helps choose between possible readings and marks doubtful ones for you to check.
3. **Works out your daily limits** from age, sex, height, weight, activity, four health conditions (diabetes, high blood pressure, high cholesterol, kidney disease) and your goal (stay healthy, lose weight, build muscle).
4. **Gives a verdict with reasons**, a largest sensible portion, and better products of the same kind from 2,338 Indian products stored in MySQL.
5. **Checks the ingredients** for 14 allergens, including "may contain" lines and Indian names such as maida, khoya and til. It also lists the names that sugar hides behind and explains additive codes such as INS 211.
6. **Estimates whether the food is ultra-processed** with a machine learning model trained on Open Food Facts.
7. **Checks the front against the back.** Claims such as "high protein", "no added sugar" or "with almonds" are compared with the pack's own ingredients and numbers, using the FSSAI rules for India.
8. **Points out what is easy to miss:** sugar split into several names so that none of them comes first, and a serving size much smaller than people eat.
9. **Estimates how much of each ingredient is inside.** Packs rarely print this. The app works out a range for each ingredient from the order of the list, any printed percentages and the nutrition table.
10. **Says what would make the food okay for you**, such as a smaller portion.

![Claims on the front, things that are easy to miss, and the estimated amount of each ingredient](docs/front-and-back.png)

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

### Amounts of ingredients

Tested on 907 Indian packs from brands that were not used to build the method. Each of their 1,744 printed percentages was hidden in turn, and the app had to give a range for it from the rest of the pack.

| Method | True amount inside the range | Middle range width |
|---|---|---|
| Order of the list only | 94.2% | 26 points |
| **Order and nutrition table** | **90.8%** | **20 points** |

- **The ranges are wide.** Only 31% are 10 points wide or less. Using the nutrition table makes them narrower but wrong a little more often: about 9 in 100 miss the true amount.
- The packs are ones that print percentages, so other packs may behave differently.
- The test was run again after one small fix that did not come from its results, and the numbers stayed the same.

### Claims on the front

Measured on 60 photos of the front of a pack. 36 of them had claims that the app knows, 75 in total.

| | Result |
|---|---|
| Claims found | 40 of 75 (53%) |
| Claims reported that were not there | 1 |
| Photos with claims that were read fully right | 14 of 36 |

- **It misses about half of the claims in a photo.** They are often small, curved, or in fancy lettering. The app asks you to add any that are missing.
- An earlier version found 46 of 97 on 64 other photos, with 6 false ones. Those photos were then used to improve it. The 60-photo test was run again after one last change to how lines are joined, with the same result.
- The answer key comes from the same AI vision model as above and has the same caveat.
- The verdicts were compared by eye with the typed-in ingredients and numbers of 79 packs, some of which had been used to build the rules. The app questioned 6 of 172 claims outright, and the pack's own data supported each of the 6. This was a check, not a score.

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

To repeat the measurements: `pip install -e ".[eval]"`, install Tesseract, then run `python eval/build_dataset.py` (downloads the photos) and `python eval/run_eval.py`. The top of `eval/eval_ingredients.py`, `eval/eval_amounts.py` and `eval/eval_claims.py` has the commands for the other tests.

## API

| Request | Purpose |
|---|---|
| `POST /api/labels` | Photo in, nutrition values out |
| `POST /api/ingredients` | Photo in, text of the ingredient list out |
| `POST /api/ingredients/check` | Ingredient text and allergies in, warnings out |
| `POST /api/front` | Photo of the front in, its text out |
| `POST /api/pack` | Front text, ingredients and values in; checked claims, things easy to miss and ingredient amounts out |
| `POST /api/advice` | Values and a profile in, advice out |
| `POST /api/profiles` | Save a profile |
| `GET`, `PUT`, `DELETE /api/profiles/{id}` | Read, change or delete it, with its history |
| `GET /api/profiles/{id}/scans` | Foods checked with this profile |

## Limits

- This is general guidance for adults, **not medical advice**. It does not cover children, pregnancy or medicines. No dietitian has reviewed the rules.
- **The allergy check misses things.** Always read the pack yourself.
- A claim check compares the pack with itself. It cannot tell whether the pack is telling the truth, and it does not decide whether a maker broke the law.
- Ingredient amounts are estimates, not measurements. They are never used for the allergy check.
- It reads labels and ingredients printed in English.
- There are no accounts. A saved profile is protected only by its random id, so add authentication before putting this on the public internet. Photos are never stored.

[How it works](docs/how-it-works.md) explains the design and the choices behind it.

## Similar projects

- [Unpackt](https://github.com/agneshmp07/unpackt) and [claimcheck](https://github.com/nandanisolankicosylab/claimcheck) also check food claims. [ClaimCheck extension](https://github.com/AnirudhKaushik0211/ClaimCheck-extension) does it in the browser.
- [recipe-estimator](https://github.com/openfoodfacts/recipe-estimator) from Open Food Facts gives one estimate for each ingredient amount. [This post](https://tomerv.github.io/posts/food-ingredients) gets ranges from the order of the list.

This project gives a range rather than one number, narrows it with the nutrition table, measures how often the range is wrong, and uses it when checking claims. No code was copied from these projects.

## Sources and licences

- Code: [MIT](LICENSE).
- Product data (`src/foodlabel/data/catalogue.csv`, `eval/labels.jsonl`) and the data behind the model: © [Open Food Facts](https://world.openfoodfacts.org) contributors, [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/).
- Sample photo (`src/foodlabel/static/sample.jpg`, [product 8901262220552](https://world.openfoodfacts.org/product/8901262220552)) and the photos in the screenshots ([product 8909081000843](https://world.openfoodfacts.org/product/8909081000843)): Open Food Facts contributors, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). Product names and packaging belong to their owners.
- What each ingredient is made of: ranges worked out from the [Ciqual 2025](https://ciqual.anses.fr/) food composition table, © ANSES.
- Claim rules: FSSAI Advertising and Claims Regulations, 2018, and Labelling and Display Regulations, 2020. Links are in [`claims.py`](src/foodlabel/claims.py). Usual serving sizes: US FDA, linked in [`tricks.py`](src/foodlabel/tricks.py).
- OCR: PP-OCR models from [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR), run through [RapidOCR](https://github.com/RapidAI/RapidOCR) (both Apache 2.0).
- Health limits: WHO, UK Department of Health, American Heart Association, American Diabetes Association, KDIGO and ICMR-NIN. Links are in [`advice.py`](src/foodlabel/advice.py).
- Allergens, sweeteners, colours and phosphates: FSSAI, WHO, UK government, National Kidney Foundation and Harvard T.H. Chan School of Public Health. Links are in [`ingredients.py`](src/foodlabel/ingredients.py).
