"""Personal advice from a nutrition panel and a profile.

Everything here is a published threshold or plain arithmetic, so each statement can be traced to a
source. There is no learned component in the verdict: a model that cannot say why is the wrong tool
for telling someone with high blood pressure what to eat.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from .reconcile import pretty


class Condition(StrEnum):
    DIABETES = "diabetes"
    HYPERTENSION = "hypertension"
    HIGH_CHOLESTEROL = "high_cholesterol"
    KIDNEY_DISEASE = "kidney_disease"


class Goal(StrEnum):
    MAINTAIN = "maintain"
    LOSE_WEIGHT = "lose_weight"
    GAIN_MUSCLE = "gain_muscle"


class Verdict(StrEnum):
    GOOD = "good_fit"
    SOMETIMES = "sometimes"
    LIMIT = "limit"
    UNKNOWN = "not_enough_information"


ACTIVITY = {"low": 1.2, "light": 1.375, "moderate": 1.55, "high": 1.725}

SOURCES = {
    "who": ("WHO, Healthy diet fact sheet", "https://www.who.int/news-room/fact-sheets/detail/healthy-diet"),
    "uk": (
        "UK Department of Health, Front of pack nutrition labelling guidance",
        "https://assets.publishing.service.gov.uk/media/5a80cd03ed915d74e33fc7c5/FoP_Nutrition_labelling_UK_guidance.pdf",
    ),
    "aha_fat": (
        "American Heart Association, Saturated fat",
        "https://www.heart.org/en/healthy-living/healthy-eating/eat-smart/fats/saturated-fats",
    ),
    "aha_salt": (
        "American Heart Association, How much sodium should I eat per day?",
        "https://www.heart.org/en/healthy-living/healthy-eating/eat-smart/sodium/how-much-sodium-should-i-eat-per-day",
    ),
    "ada": ("ADA, Standards of Care in Diabetes 2026, section 5", "https://pmc.ncbi.nlm.nih.gov/articles/PMC12690188"),
    "kdigo": (
        "KDIGO 2024 CKD guideline",
        "https://kdigo.org/wp-content/uploads/2024/03/KDIGO-2024-CKD-Guideline.pdf",
    ),
    "issn": ("ISSN position stand: protein and exercise (2017)", "https://pubmed.ncbi.nlm.nih.gov/28642676/"),
    "msj": ("Mifflin et al. 1990, resting energy expenditure", "https://pubmed.ncbi.nlm.nih.gov/2305711/"),
    "icmr": (
        "ICMR-NIN, Dietary Guidelines for Indians 2024",
        "https://www.nin.res.in/dietaryguidelines/pdfjs/locale/DGI24thJune2024fin.pdf",
    ),
}

# Low and high cut-offs per 100 g of food and per 100 ml of drink (UK guidance, tables 2 and 3).
# Sodium is the guidance's salt value divided by 2.5.
TRAFFIC_FOOD = {"fat_g": (3.0, 17.5), "saturated_fat_g": (1.5, 5.0), "sugars_g": (5.0, 22.5), "sodium_mg": (120, 600)}
TRAFFIC_DRINK = {
    "fat_g": (1.5, 8.75), "saturated_fat_g": (0.75, 2.5), "sugars_g": (2.5, 11.25), "sodium_mg": (120, 300),
}  # fmt: skip

SHARE_HIGH = 0.30  # one portion using this much of a daily limit counts as high
SHARE_NOTABLE = 0.15
PORTION_SHARE = 0.20  # the suggested largest portion stays under this share of every limit


@dataclass(frozen=True)
class Profile:
    age: int
    sex: str  # "female", "male" or "unspecified"
    height_cm: float
    weight_kg: float
    activity: str = "light"
    conditions: frozenset[Condition] = frozenset()
    goal: Goal = Goal.MAINTAIN


@dataclass(frozen=True)
class Limit:
    nutrient: str
    amount: float
    why: str
    source: str
    priority: bool = False  # this limit matters more because of a condition or goal


@dataclass
class Budget:
    energy_kcal: float
    limits: dict[str, Limit] = field(default_factory=dict)
    targets: dict[str, Limit] = field(default_factory=dict)


@dataclass(frozen=True)
class Reason:
    tone: str  # "bad", "caution", "good" or "info"
    nutrient: str | None
    text: str
    source: str | None = None


@dataclass
class Advice:
    verdict: Verdict
    headline: str
    reasons: list[Reason]
    levels: dict[str, str]
    shares: dict[str, float]
    portion_g: float
    max_portion_g: float | None
    budget: Budget
    needed: list[str]  # what would have to change for this portion to be fine
    score: float  # lower is better; used only to rank alternatives


def energy_need(profile: Profile) -> float:
    """Daily energy from the Mifflin-St Jeor equation, activity and goal."""
    offset = {"male": 5, "female": -161}.get(profile.sex, -78)  # midpoint when not given
    resting = 10 * profile.weight_kg + 6.25 * profile.height_cm - 5 * profile.age + offset
    need = resting * ACTIVITY[profile.activity]
    if profile.goal is Goal.LOSE_WEIGHT:
        # 500 kcal below need, but never below resting expenditure.
        return max(need - 500, resting, 1200)
    if profile.goal is Goal.GAIN_MUSCLE:
        return need + 250
    return max(need, 1200)


def daily_budget(profile: Profile) -> Budget:
    """Daily limits and targets for one person."""
    energy = energy_need(profile)
    has = profile.conditions.__contains__
    losing = profile.goal is Goal.LOSE_WEIGHT
    budget = Budget(round(energy))

    def limit(nutrient: str, amount: float, why: str, source: str, priority: bool = False) -> None:
        budget.limits[nutrient] = Limit(nutrient, round(amount, 1), why, source, priority)

    if has(Condition.DIABETES) or losing:
        reason = "diabetes" if has(Condition.DIABETES) else "weight loss"
        limit("sugars_g", energy * 0.05 / 4, f"5% of energy, the stricter WHO level, because of {reason}", "who", True)
    else:
        limit("sugars_g", energy * 0.10 / 4, "10% of energy", "who")
    if has(Condition.HIGH_CHOLESTEROL):
        limit("saturated_fat_g", energy * 0.06 / 9, "6% of energy because of high cholesterol", "aha_fat", True)
    else:
        limit("saturated_fat_g", energy * 0.10 / 9, "10% of energy", "who")
    limit("trans_fat_g", energy * 0.01 / 9, "1% of energy", "who", has(Condition.HIGH_CHOLESTEROL))
    if has(Condition.HYPERTENSION):
        limit("sodium_mg", 1500, "1,500 mg, the stricter AHA goal, because of high blood pressure", "aha_salt", True)
    else:
        kidney = has(Condition.KIDNEY_DISEASE)
        limit("sodium_mg", 2000, "2,000 mg (5 g salt)", "kdigo" if kidney else "who", kidney)
    limit("fat_g", energy * 0.30 / 9, "30% of energy", "who")
    limit("energy_kcal", energy, "your estimated daily energy", "msj", losing)

    fibre = max(25.0, 14 * energy / 1000) if has(Condition.DIABETES) else 25.0
    budget.targets["fibre_g"] = Limit("fibre_g", round(fibre, 1), "at least this much", "ada" if fibre > 25 else "who")
    if has(Condition.KIDNEY_DISEASE):
        limit("protein_g", 0.8 * profile.weight_kg, "0.8 g per kg because of kidney disease", "kdigo", True)
    elif profile.goal is Goal.GAIN_MUSCLE:
        budget.targets["protein_g"] = Limit(
            "protein_g", round(1.6 * profile.weight_kg, 1), "1.6 g per kg for building muscle", "issn"
        )
    return budget


def traffic_light(nutrient: str, value: float, is_liquid: bool) -> str | None:
    cutoffs = (TRAFFIC_DRINK if is_liquid else TRAFFIC_FOOD).get(nutrient)
    if cutoffs is None:
        return None
    low, high = cutoffs
    return "low" if value <= low else "high" if value > high else "medium"


def _amount(nutrient: str, value: float) -> str:
    unit = nutrient.rsplit("_", 1)[1]
    return f"{value:.0f} {unit}" if value >= 10 else f"{value:.1f} {unit}"


def advise(
    values: dict[str, float],
    profile: Profile,
    portion_g: float,
    is_liquid: bool = False,
    ultra_processed: float | None = None,
) -> Advice:
    """Judge one food for one person, eating `portion_g` grams (or ml) of it."""
    budget = daily_budget(profile)
    unit = "ml" if is_liquid else "g"
    reasons: list[Reason] = []
    levels: dict[str, str] = {}
    shares: dict[str, float] = {}
    largest: list[float] = []
    needed: list[tuple[float, str]] = []
    serious = moderate = 0
    score = 0.0

    # Limits are about free sugars. Added sugar is the closest figure a label prints; total sugar
    # overstates it for milk and fruit, so say which one was used.
    intake = dict(values)
    names = {n: pretty(n).lower() for n in budget.limits}
    names["sugars_g"] = "sugar"
    if "added_sugars_g" in values:
        intake["sugars_g"] = values["added_sugars_g"]
        names["sugars_g"] = "added sugar"
    elif "sugars_g" in values:
        reasons.append(
            Reason("info", "sugars_g", "The label gives no added-sugar figure, so total sugar is counted instead.")
        )

    for nutrient, limit in budget.limits.items():
        if nutrient not in intake:
            continue
        per_100 = intake[nutrient]
        share = per_100 * portion_g / 100 / limit.amount
        shares[nutrient] = round(share, 3)
        level = traffic_light(nutrient, values.get(nutrient, per_100), is_liquid)
        if level:
            levels[nutrient] = level
        weight = 2.0 if limit.priority else 1.0
        score += weight * per_100 / limit.amount
        if per_100 > 0:
            largest.append(PORTION_SHARE * limit.amount / per_100 * 100)
        if share >= SHARE_HIGH and nutrient != "fat_g":
            enough = PORTION_SHARE * limit.amount / portion_g * 100
            name = names[nutrient] if nutrient != "energy_kcal" else "energy"
            needed.append(
                (
                    share,
                    f"{name}: at most {_amount(nutrient, enough)} per 100 {unit} (now {_amount(nutrient, per_100)})",
                )
            )
        if nutrient == "energy_kcal":
            if share > SHARE_HIGH:
                moderate += 1
                reasons.append(
                    Reason("caution", nutrient, f"One portion is {share:.0%} of your daily energy.", limit.source)
                )
            continue
        amount = _amount(nutrient, per_100 * portion_g / 100)
        text = (
            f"{amount} of {names[nutrient]} in {portion_g:g} {unit} is {share:.0%} of your daily limit ({limit.why})."
        )
        if share >= SHARE_HIGH:
            # Total fat alone is a weak signal: nuts and oils are high in it.
            if nutrient == "fat_g":
                moderate += 1
                reasons.append(Reason("caution", nutrient, text, limit.source))
            else:
                serious += 1
                reasons.append(Reason("bad", nutrient, text, limit.source))
        elif share >= SHARE_NOTABLE or (limit.priority and level == "high" and share >= 0.05):
            moderate += 1
            reasons.append(Reason("caution", nutrient, text, limit.source))
        elif limit.priority and nutrient != "trans_fat_g":
            reasons.append(Reason("good", nutrient, text, limit.source))

    high = [n for n, level in levels.items() if level == "high" and n != "fat_g"]
    if high:
        listed = " and ".join(pretty(n).lower() for n in high)
        reasons.append(Reason("caution", high[0], f"High in {listed} per 100 {unit}, whatever the portion.", "uk"))
        moderate += 1

    fibre = values.get("fibre_g")
    if fibre is not None and fibre * portion_g / 100 >= 0.1 * budget.targets["fibre_g"].amount:
        share = fibre * portion_g / 100 / budget.targets["fibre_g"].amount
        text = f"{_amount('fibre_g', fibre * portion_g / 100)} of fibre, {share:.0%} of what you need in a day."
        reasons.append(Reason("good", "fibre_g", text, budget.targets["fibre_g"].source))
        score -= 0.2
    protein_target = budget.targets.get("protein_g")
    if protein_target and "protein_g" in values:
        share = values["protein_g"] * portion_g / 100 / protein_target.amount
        if share >= 0.1:
            amount = _amount("protein_g", values["protein_g"] * portion_g / 100)
            text = f"{amount} of protein, {share:.0%} of your daily target."
            reasons.append(Reason("good", "protein_g", text, protein_target.source))
        score -= values["protein_g"] / protein_target.amount
    if ultra_processed is not None and ultra_processed >= 0.8:
        text = (
            f"The numbers look like an ultra-processed food (model estimate, {ultra_processed:.0%}). "
            "Check the ingredient list; Indian guidelines advise keeping these to a minimum."
        )
        reasons.append(Reason("info", None, text, "icmr"))

    missing = [
        pretty(n).lower()
        for n, limit in budget.limits.items()
        if n not in intake
        and (limit.priority or n in {"energy_kcal", "sugars_g", "saturated_fat_g", "sodium_mg"})
        and n != "trans_fat_g"
    ]
    if missing:
        reasons.append(Reason("info", None, "Not on the label or not readable: " + ", ".join(missing) + "."))

    verdict, headline = _verdict(serious, moderate, bool(missing))
    order = {"bad": 0, "caution": 1, "good": 2, "info": 3}
    reasons.sort(key=lambda r: order[r.tone])
    # Portions of 500 g and more are not worth warning about, and near-zero amounts would allow any portion.
    portion_cap = min(largest, default=500.0)
    # Rounded down, so that the portion that is suggested stays within the limits.
    rounded = 5.0 * (portion_cap // 5) if portion_cap >= 5 else max(1.0, portion_cap // 1)
    max_portion = rounded if portion_cap < 500 else None
    return Advice(
        verdict, headline, reasons, levels, shares, portion_g,
        max_portion, budget, [text for _, text in sorted(needed, reverse=True)], round(score, 4),
    )  # fmt: skip


def _verdict(serious: int, moderate: int, incomplete: bool) -> tuple[Verdict, str]:
    if serious:
        return Verdict.LIMIT, "Best kept small or rare for you"
    if moderate:
        return Verdict.SOMETIMES, "Fine now and then"
    if incomplete:
        return Verdict.UNKNOWN, "Not enough on the label to judge"
    return Verdict.GOOD, "A good fit for you"
