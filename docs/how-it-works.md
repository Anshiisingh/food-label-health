# How it works

## From photo to numbers

```
photo -> OCR -> try several layouts -> choose consistent values -> cut out the table,
enlarge it, even the lighting -> OCR again -> fill gaps from the first reading
```

**OCR (`ocr.py`).** PP-OCR finds text regions and reads each one. It returns text with a position, but no table structure.

**Parsing (`parse.py`).** Finds nutrient names ("Saturated fat", "of which sugars") and pairs each with the numbers beside it. Column headings say whether a number is per 100 g, per serving or a percentage of the daily value. The result is a list of *candidates* for each nutrient, and each has a penalty for how doubtful it is. For example, "119" might be printed, or it might be "11.9" with the dot lost, which costs more.

**Choosing values (`reconcile.py`).** Tries every combination of candidates for energy, fat, carbohydrate and protein. The cost of a combination is its penalties plus how far it is from energy = 4 × protein + 4 × carbohydrate + 9 × fat. The cheapest one wins. The energy term has a cap, because some real labels do not add up, and clear print should win over arithmetic.

**Reading twice (`reader.py`).** Small print is the most common cause of errors. The first pass finds the table. The second reads only the table, cut from the full-size photo and enlarged so that letters are about 34 pixels high. The better-scoring pass is kept, and the other fills gaps.

Photos also arrive sideways or tilted, so parsing is tried under several orientations and row slopes, and the most complete and consistent result is kept.

## From numbers to advice

`advice.py` turns a profile into daily limits:

| Limit | Usual | Changes when |
|---|---|---|
| Energy | Mifflin-St Jeor equation × activity | Losing weight: 500 kcal less. Building muscle: 250 kcal more |
| Added sugar | 10% of energy | Diabetes or losing weight: 5% |
| Saturated fat | 10% of energy | High cholesterol: 6% |
| Sodium | 2,000 mg | High blood pressure: 1,500 mg |
| Protein | no limit | Kidney disease: at most 0.8 g per kg. Building muscle: aim for 1.6 g per kg |

A portion that uses 30% or more of a limit is "high". From 15% it is "watch". These two cut-offs, the 20% used for the suggested portion, and the energy changes for each goal are design choices of this project. The limits come from the linked sources.

## The machine learning part

The model answers one question: do these numbers look like an ultra-processed food? The pack's nutrition table does not say, and the ingredient list is often on another side.

- **Features:** the nutrition values plus ratios such as sugar as a share of carbohydrate (`features.py`, shared by training and the app so they cannot drift apart).
- **Model:** gradient boosted trees. They handle missing values, which are common on labels.
- **Split by brand:** one brand's products are alike, so a random split would let the model recognise brands and score too well.
- **Calibration:** when it says 75%, about 75% of those foods are ultra-processed on the test set. That is what makes it fair to show a percentage.

## Design questions

**Why not send the photo to a large vision model?** It would probably read some labels better, but it costs money per photo, sends health-related photos to another company, and can invent plausible numbers. These OCR models run on a normal CPU in a few seconds. Comparing the two is a good next step.

**Why is the verdict not machine learning?** There is no trustworthy dataset of "this food is right for this person", and people with a health condition should be able to see why.

**Why MySQL?** Products, profiles and history are ordinary related tables. Deleting a profile deletes its history, and the category index keeps the search for alternatives short.

**What was the hardest error?** The per-serving column being read as per 100 g. Every number is then wrong by the same factor, so they still agree with each other. A likely fix is to train a small model that detects table columns.

**What was a surprise?** The public dataset's own values matched the photo only 86% of the time, which made the app look worse than it was. Checking labels against the photos exposed that.
