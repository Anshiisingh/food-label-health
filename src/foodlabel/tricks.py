"""Point out how a pack can make a food look better than it is.

Splitting: ingredients are listed by weight, so three kinds of sugar can each stand below the flour
even when all sugar together weighs more. Small servings: every "per serving" number looks good when
the serving is a third of what people eat.
"""

from __future__ import annotations

from dataclasses import dataclass

from .amounts import Recipe, is_sugar

RACC = (
    "US FDA, amounts customarily eaten at one time (21 CFR 101.12)",
    "https://www.ecfr.gov/current/title-21/chapter-I/subchapter-B/part-101/subpart-A/section-101.12",
)
LISTING = (
    "FSSAI, Labelling and Display Regulations 2020, regulation 5(2)(b)",
    "https://www.fssai.gov.in/docs/food-law/regulations/Comp_Labelling_Display_Version_IX_04_12_2026.pdf",
)
# India sets no usual amounts, so these are the American ones. Only kinds of food with one clear amount
# in grams are listed (ml for drinks).
USUAL_AMOUNT = {
    "Biscuits and cakes": 30.0, "Breakfast cereals": 40.0, "Chips and namkeen": 30.0, "Bread": 50.0,
    "Chocolate": 30.0, "Nuts and nut butters": 30.0, "Cheese and paneer": 30.0, "Soft drinks": 360.0, "Juices": 240.0,
}  # fmt: skip
SMALL_SERVING = 0.7  # a serving below this share of the usual amount is worth a remark


@dataclass(frozen=True)
class Trick:
    tone: str  # "caution" or "info"
    text: str
    source: tuple[str, str]


def split_sugar(recipe: Recipe | None) -> Trick | None:
    """Do several sugars together weigh more than the ingredient that is listed first?"""
    if recipe is None or len(recipe.items) < 3 or is_sugar(recipe.items[0]):
        return None
    sugars = [i for i, item in enumerate(recipe.items) if is_sugar(item)]
    names = list(dict.fromkeys(recipe.items[i].name.lower() for i in sugars))
    if len(names) < 2:
        return None
    first = recipe.items[0].name.lower()
    weights = [1.0 if i in sugars else 0.0 for i in range(recipe.size)]
    weights[0] = -1.0
    least, _ = recipe.extremes(weights)
    low, high = recipe.together(sugars)
    printed = sum(recipe.items[i].percent or 0.0 for i in sugars)  # exact, unlike the estimates
    low, high = max(low, printed), max(high, printed)
    listed = f"{', '.join(names[:-1])} and {names[-1]}"
    amount = f"Together they are about {low:.0f}% to {high:.0f}% of the food"
    if least > 0:
        text = f"Sugar is split into {len(names)} names: {listed}. {amount}, more than the first ingredient, {first}."
        return Trick("caution", text, LISTING)
    if low >= 5:
        return Trick("info", f"Sugar appears under {len(names)} names: {listed}. {amount}.", LISTING)
    return None


def small_serving(serving: float | None, category: str | None) -> Trick | None:
    usual = USUAL_AMOUNT.get(category or "")
    if not serving or not usual or serving >= SMALL_SERVING * usual:
        return None
    unit = "ml" if category in {"Soft drinks", "Juices"} else "g"
    text = (
        f"The pack counts {serving:g} {unit} as one serving. People usually have about {usual:g} {unit} at a time, "
        f"so expect about {usual / serving:.1f} times its per-serving numbers."
    )
    return Trick("caution", text, RACC)
