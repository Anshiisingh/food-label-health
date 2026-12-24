# How it works

## From photo to numbers

```
photo -> OCR -> try several layouts -> choose consistent values -> cut out the table,
enlarge it, even the lighting -> OCR again -> fill gaps from the first reading
```

**OCR (`ocr.py`).** PP-OCR finds text regions and reads each one. It returns text with a position, but no table structure.

**Parsing (`parse.py`).** Finds nutrient names ("Saturated fat", "of which sugars") and pairs each with the numbers beside it. Column headings say whether a number is per 100 g, per serving or a percentage of the daily value. The result is a list of *candidates* for each nutrient, and each has a penalty for how doubtful it is. For example, "119" might be printed, or it might be "11.9" with the dot lost, which costs more.

**Per 100 g or per serving?** Many packs print both, and OCR often loses the headings. Within one label, the per-serving column is always the same fraction of the per-100 g column: a 30 g serving gives 0.3 for energy, fat, sugar and salt alike. A "% of daily value" column has no such constant ratio. So the parser looks for a pair of columns with one ratio, and compares it with the serving size when that is printed. If nothing shows what the numbers are per, the app asks.

**Choosing values (`reconcile.py`).** Tries every combination of candidates for energy, fat, carbohydrate and protein. The cost of a combination is its penalties plus how far it is from energy = 4 × protein + 4 × carbohydrate + 9 × fat. The cheapest one wins. The energy term has a cap, because some real labels do not add up, and clear print should win over arithmetic.

**Reading twice (`reader.py`).** Small print is the most common cause of errors. The first pass finds the table. The second reads only the table, cut from the full-size photo and enlarged so that letters are about 34 pixels high. The better-scoring pass is kept, and the other fills gaps.

Photos also arrive sideways or tilted, so parsing is tried under several orientations and row slopes, and the most complete and consistent result is kept.

## From photo to ingredient warnings

```
photo -> OCR of the whole photo + four enlarged parts -> merge -> paragraphs in reading order
-> allergens, sugars, additive codes -> warnings for this person
```

**Reading everything (`reader.py`, `layout.py`).** One look at the whole photo skips some lines of small or curved print. For a nutrition table that costs a number. Here the skipped line might say "contains milk". So the photo is read again in four overlapping, enlarged parts, and where readings overlap the longer and surer one is kept. Lines are then grouped into paragraphs, because "may / contain traces of nuts" must stay one sentence even when a table is printed beside it.

**Finding allergens (`ingredients.py`).** Plain rules, not machine learning, so each warning can show the words that caused it.

- The whole text is searched, not only the list, in case the heading was lost.
- One wrong letter is forgiven ("AImond", "Sora"), with a list of ordinary words that must not match ("custard" is not mustard, "sulphate" is not sulphite).
- "Contains", "may contain" and "possibly" are kept apart. INS 322 is lecithin, often from soya, so without a named source it is "possibly".
- Coconut milk, cocoa butter, buckwheat and nutmeg are not allergens in disguise. "Gluten-free oats" still warns about oats.

**The two kinds of mistake are not equal.** A false alarm costs a look at the pack. A miss can put someone in hospital. So doubtful cases warn, and the app never says "safe" or "free from". A property-based test checks that on random text.

## How much of each ingredient

**The question.** A pack says "wheat flour, sugar, palm oil, almonds (5%)". How much sugar is that? The pack does not say, but it leaves clues.

**The clues (`amounts.py`).** Give each ingredient an unknown share, then write down what must be true:

1. The shares add up to 100%.
2. Each ingredient weighs at least as much as the next one, because the law asks for that order.
3. A printed percentage fixes that share, give or take rounding and water lost in baking.
4. The nutrients of the ingredients must add up to the nutrition table. Palm oil is nearly all fat, so 20 g of fat per 100 g leaves room for only so much palm oil. What each ingredient can contain comes from a food composition table, as a range (`composition.csv`, made by `eval/build_composition.py`).
5. Water can leave during baking, so the finished food may weigh less than what went in.

All of these are straight-line rules, so this is a *linear program*. For each ingredient the solver is asked twice: what is the smallest share that breaks no rule, and what is the largest? Those two answers are the range.

**Why a range and not one number?** Many recipes fit the same pack. One number would look exact and hide that.

**When nothing fits,** for example because a value was misread, the nutrition table is left out and only the order and printed percentages are used. If those do not fit either, no amounts are shown.

**How it was tested.** Some packs print real percentages. Hiding one and checking whether it lands inside the range gives an honest score. Brands were split in advance, 60% to build with and 40% to test on.

## Front against back

**Claims (`claims.py`).** Each claim gets one of four answers: *matches*, *read the back* (not untrue, but the back tells more), *does not match*, or *cannot tell*. "High protein" is compared with the FSSAI limit and the nutrition table. "No palm oil" is looked up in the ingredient list. "With almonds" uses the printed percentage, or the range from the section above.

**Accusing a pack wrongly is the worst mistake here,** so doubt always gives *cannot tell*. If the nutrition table and the ingredient list do not fit together, one was probably misread, and the app does not say *does not match* on the strength of the table. The same goes for words that are only found by joining different lines. "Gluten free" is never confirmed, because the app must not tell anyone that a food is safe for an allergy.

**Tricks (`tricks.py`).** If sugar comes in under several names, each can sit low in the list. The same linear program answers whether all of them *together* must weigh more than the first ingredient. If that holds for every recipe that fits, the app says so. A serving far below the amount people usually eat is pointed out too.

**Reading a front (`reader.py`).** Fronts are harder than tables: big letters, curves, and badges with words stacked on top of each other. The photo is read in several enlarged parts, and stacked words are grouped into one badge, so "Source of Protein" beside "Rich in Fibre" does not become "Protein Rich".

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

**"What would make this okay?"** The answer is the largest portion that stays within a fifth of every daily limit, rounded down to 5 g. Rounding down matters, because a portion rounded up could go over the limit it is meant to respect.

## The machine learning part

The model answers one question: do these numbers look like an ultra-processed food? The pack's nutrition table does not say, and the ingredient list is often on another side of the pack.

- **Features:** the nutrition values plus ratios such as sugar as a share of carbohydrate (`features.py`, shared by training and the app so they cannot drift apart).
- **Model:** gradient boosted trees. They handle missing values, which are common on labels.
- **Split by brand:** one brand's products are alike, so a random split would let the model recognise brands and score too well.
- **Calibration:** when it says 75%, about 75% of those foods are ultra-processed on the test set. That is what makes it fair to show a percentage.

## Design questions

**Why not send the photo to a large vision model?** It would probably read some labels better, but it costs money per photo, sends health-related photos to another company, and can invent plausible numbers. These OCR models run on a normal CPU in a few seconds. Comparing the two is a good next step.

**Why is the verdict not machine learning?** There is no trustworthy dataset of "this food is right for this person", and people with a health condition should be able to see why.

**Why MySQL?** Products, profiles and history are ordinary related tables. Deleting a profile deletes its history, and the category index keeps the search for alternatives short.

**What was the hardest error?** The per-serving column being read as per 100 g. Every number is then wrong by the same factor, so they still agree with each other and the arithmetic check sees nothing. The fix was to use that constant factor as the clue instead of fighting it.

**What was a surprise?** The public dataset's own values matched the photo only 86% of the time, which made the app look worse than it was. Checking labels against the photos exposed that.
