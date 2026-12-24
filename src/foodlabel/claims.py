"""Check the claims on the front of a pack against its own back.

The rules come from India's Food Safety and Standards (Advertising and Claims) Regulations, 2018:
Schedule I for claims about nutrients and regulation 6 for "no added ..." claims. Nothing here decides if
a maker broke the law. A claim is only called into question when the pack's own words or numbers
disagree with it, and every answer shows what it is based on.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum

from .additives import SWEETENERS
from .amounts import Recipe, classes, is_sugar
from .ingredients import find_additives
from .recipe import Ingredient


class Status(StrEnum):
    CONFLICT = "conflict"  # the pack's own list or table disagrees
    FINE_PRINT = "fine_print"  # not untrue, but the back tells more
    FITS = "fits"
    UNCLEAR = "unclear"  # the pack does not give what is needed


@dataclass(frozen=True)
class Claim:
    words: str  # as read on the pack
    status: Status
    text: str
    rule: str | None = None  # a key of RULES
    kind: str = ""  # which claim this is, such as "no preservatives"


COMPENDIUM = (
    "https://www.fssai.gov.in/upload/uploadfiles/files/Compendium_Advertising_Claims_Regulations_14_12_2022.pdf"
)
LABELLING = "https://www.fssai.gov.in/docs/food-law/regulations/Comp_Labelling_Display_Version_IX_04_12_2026.pdf"
RULES = {
    "schedule_1": ("FSSAI, Advertising and Claims Regulations 2018, Schedule I", COMPENDIUM),
    "no_sugar": ("FSSAI, Advertising and Claims Regulations 2018, regulation 6(1)", COMPENDIUM),
    "no_salt": ("FSSAI, Advertising and Claims Regulations 2018, regulation 6(2)", COMPENDIUM),
    "no_additive": ("FSSAI, Advertising and Claims Regulations 2018, regulation 6(3)", COMPENDIUM),
    "words": ("FSSAI, Advertising and Claims Regulations 2018, Schedule V", COMPENDIUM),
    "percentage": ("FSSAI, Labelling and Display Regulations 2020, regulation 5(2)(g)", LABELLING),
}

# The protein rule is a share of the ICMR-NIN allowance: 45.7 g a day for a woman, 54 g for a man.
# A claim is only called into question when it misses both.
PROTEIN_RDA = 45.7


@dataclass(frozen=True)
class Pack:
    text: str  # all text of the ingredient side
    items: list[Ingredient]
    nutrition: Mapping[str, float]  # per 100 g or 100 ml
    is_liquid: bool = False
    serving: float | None = None
    recipe: Recipe | None = None
    foods: list[tuple[Ingredient, int]] = field(default_factory=list)  # every ingredient with its top-level place
    adds_up: bool = True  # False when no recipe with these ingredients could give these nutrition values

    @staticmethod
    def of(
        text: str,
        items: list[Ingredient],
        nutrition: Mapping[str, float],
        is_liquid: bool = False,
        serving: float | None = None,
        recipe: Recipe | None = None,
        adds_up: bool = True,
    ) -> Pack:
        foods: list[tuple[Ingredient, int]] = []

        def walk(item: Ingredient, place: int) -> None:
            foods.append((item, place))
            for part in item.parts:
                walk(part, place)

        for place, item in enumerate(items):
            walk(item, place)
        return Pack(text, items, nutrition, is_liquid, serving, recipe, foods, adds_up)


# --- claims about nutrients -------------------------------------------------------------------------

NO = r"(?:\b(?:zero|no|without)|(?<![\d.,])\b0\s*(?:g|mg|%)?)\s*"
HIGH = r"(?:\bhigh\s*(?:in\s*|on\s*)?|\brich\s*(?:in\s*)?|\bloaded\s*with\s*|\bpacked\s*with\s*)"
SOURCE = r"\bsource\s*of\s*(?:(?!high|rich|low|no\b|made)[\w+]+[\s,&*]*){0,3}?"
LOW = r"\blow\s*(?:in\s*)?"


@dataclass(frozen=True)
class NutrientRule:
    pattern: str
    name: str
    nutrient: str
    solid: float | None
    liquid: float | None
    least: bool = False  # the value must be at least this much, not at most


_RULES = (
    NutrientRule(rf"(?<!%\s)(?<!%)(?<!trans)(?<!trans )(?<!saturated )\bfat\s*free\b|{NO}fat\b", "fat free", "fat_g", 0.5, 0.5),
    NutrientRule(rf"{LOW}fat\b", "low fat", "fat_g", 3, 1.5),
    NutrientRule(rf"{LOW}saturated\s*fat\b", "low saturated fat", "saturated_fat_g", 1.5, 0.75),
    NutrientRule(rf"\btrans[\s-]*fats?\s*fre[el]\b|{NO}trans[\s-]*fats?\b", "free from trans fat", "trans_fat_g", 0.2, 0.2),
    NutrientRule(rf"(?<!refined )(?<!added )\bsugar\s*free\b|{NO}sugar\b(?!\s*added)", "sugar free", "sugars_g", 0.5, 0.5),
    NutrientRule(rf"{LOW}sugar\b", "low sugar", "sugars_g", 5, 2.5),
    NutrientRule(rf"{LOW}(?:sodium|salt)\b", "low sodium", "sodium_mg", 120, 120),
    NutrientRule(rf"{LOW}(?:calorie|energy|cal\b)", "low energy", "energy_kcal", 40, 20),
    NutrientRule(rf"{NO}calories?\b|\bcalorie\s*free\b", "calorie free", "energy_kcal", None, 4),
    NutrientRule(rf"{HIGH}(?:dietary\s*)?fib(?:re|er)\b|\bfib(?:re|er)\s*rich\b(?!\s*in\b)", "high fibre", "fibre_g", 6, 3, True),
    NutrientRule(rf"{SOURCE}(?:dietary\s*)?fib(?:re|er)\b", "source of fibre", "fibre_g", 3, 1.5, True),
    NutrientRule(rf"{HIGH}proteins?\b|\bprotein\s*rich\b(?!\s*in\b)", "high protein", "protein_g", 0.2 * PROTEIN_RDA, 0.1 * PROTEIN_RDA, True),
    NutrientRule(rf"{SOURCE}proteins?\b", "source of protein", "protein_g", 0.1 * PROTEIN_RDA, 0.05 * PROTEIN_RDA, True),
)  # fmt: skip


def _amount(nutrient: str, value: float) -> str:
    unit = nutrient.rsplit("_", 1)[1]
    return f"{value:.0f} {unit}" if unit != "g" or value >= 100 else f"{value:.1f} {unit}".replace(".0 ", " ")


def _nutrients(front: str, pack: Pack) -> list[Claim]:
    claims: list[Claim] = []
    unit = "100 ml" if pack.is_liquid else "100 g"
    for rule in _RULES:
        match = re.search(rule.pattern, front, re.I)
        if match:
            claims.append(replace(_nutrient(rule, _tidy(match[0]), unit, pack), kind=rule.name))
    return claims


def _nutrient(rule: NutrientRule, words: str, unit: str, pack: Pack) -> Claim:
    limit = rule.liquid if pack.is_liquid else rule.solid
    value = pack.nutrition.get(rule.nutrient)
    if value is None:
        text = f"The nutrition table was not read or gives no {_NUTRIENT[rule.nutrient]}, so this cannot be checked."
        return Claim(words, Status.UNCLEAR, text, "schedule_1")
    if limit is None:
        text = "FSSAI sets a limit for this claim only for drinks."
        return Claim(words, Status.UNCLEAR, text, "schedule_1")
    side = "at least" if rule.least else "less than" if rule.nutrient == "trans_fat_g" else "at most"
    need = f"“{rule.name.capitalize()}” needs {side} {_amount(rule.nutrient, limit)} per {unit}"
    has = f"this food has {_amount(rule.nutrient, value)}"
    if rule.least:
        ok, other = value >= limit, _other_ways(rule, value, pack)
        if other and not ok:
            return Claim(words, Status.FITS, other, "schedule_1")
    else:
        ok = value < limit if rule.nutrient == "trans_fat_g" else value <= limit
    status = Status.FITS if ok else Status.CONFLICT
    text = f"{need}, and {has}."
    if not ok and not pack.adds_up:
        # Often a table per serving that was read as per 100 g, or a digit that was misread.
        text = f"{text} But these numbers do not go with the ingredient list, so check that they were read right."
        return Claim(words, Status.UNCLEAR, text, "schedule_1")
    if ok and rule.nutrient == "protein_g" and rule.least and value < limit * 54 / PROTEIN_RDA:
        status, text = Status.FINE_PRINT, f"{text} That is enough only if a woman's daily allowance is the measure."
    if ok and rule.name == "sugar free":
        sweet = _sweeteners(pack)
        starch = next((i.name for i, _ in pack.foods if re.search(r"malto\s*dextrin", i.name, re.I)), None)
        if sweet:
            status, text = Status.FINE_PRINT, f"{text} It is sweetened with {_and(sweet)} instead."
        elif starch:
            status, text = (
                Status.FINE_PRINT,
                f"{text} It does contain maltodextrin, a starch that does not count as sugar on the label.",
            )
    if ok and rule.nutrient == "trans_fat_g" and re.search(r"(?<!non[\s-])hydrogenated", pack.text, re.I):
        status, text = (
            Status.FINE_PRINT,
            f"{text} The list does name hydrogenated fat, a possible source of trans fat.",
        )
    return Claim(words, status, text, "schedule_1")


_NUTRIENT = {
    "fat_g": "fat", "saturated_fat_g": "saturated fat", "trans_fat_g": "trans fat", "sugars_g": "sugar",
    "sodium_mg": "sodium", "energy_kcal": "energy", "fibre_g": "fibre", "protein_g": "protein",
}  # fmt: skip


def _other_ways(rule: NutrientRule, value: float, pack: Pack) -> str:
    """Fibre and protein claims may also be met per 100 kcal, and protein per serving."""
    energy = pack.nutrition.get("energy_kcal")
    assert rule.liquid is not None and rule.solid is not None
    if energy and value / energy * 100 >= rule.liquid:
        return (
            f"It has {_amount(rule.nutrient, value / energy * 100)} per 100 kcal, "
            f"and the claim needs {_amount(rule.nutrient, rule.liquid)}."
        )
    if rule.nutrient == "protein_g" and pack.serving and value * pack.serving / 100 >= rule.solid:
        return (
            f"It has {_amount(rule.nutrient, value * pack.serving / 100)} per serving, "
            f"and the claim needs {_amount(rule.nutrient, rule.solid)}."
        )
    return ""


def _sweeteners(pack: Pack) -> list[str]:
    found = [a.name for a in find_additives(pack.text) if re.sub(r"\D", "", a.code) in SWEETENERS]
    for word in ("sucralose", "aspartame", "acesulfame", "saccharin", "stevia", "maltitol", "sorbitol", "erythritol"):
        if re.search(word, pack.text, re.I) and not any(word in name.lower() for name in found):
            found.append(word)
    return found


# --- "no added ..." ---------------------------------------------------------------------------------


def _listed(pack: Pack, pattern: str) -> list[str]:
    return list(dict.fromkeys(i.name.lower() for i, _ in pack.foods if re.search(pattern, i.name, re.I)))[:3]


def _codes(pack: Pack, low: int, high: int) -> list[str]:
    return [
        f"INS {a.code} ({a.name})" for a in find_additives(pack.text) if low <= int(re.sub(r"\D", "", a.code)) <= high
    ]


def _preservatives(pack: Pack) -> list[str]:
    found = [
        name
        for low, high in ((200, 203), (210, 235), (239, 252), (280, 283))
        for name in _codes(pack, low, high)
    ]  # fmt: skip
    return found or _listed(pack, r"preservative|benzoate|sorbate|metabisul(?:ph|f)ite")


def _colours(pack: Pack) -> list[str]:
    artificial = {102, 104, 110, 122, 123, 124, 127, 129, 132, 133, 142, 143, 151, 155}
    found = [a for a in find_additives(pack.text) if int(re.sub(r"\D", "", a.code)) in artificial]
    return [f"INS {a.code} ({a.name})" for a in found] or _listed(
        pack, r"(?:synthetic|artificial)\s*(?:food\s*)?colou?r"
    )


def _any_colour(pack: Pack) -> list[str]:
    return _codes(pack, 100, 199) or _listed(pack, r"\bcolou?r")


def _palm(pack: Pack) -> list[str]:
    return _listed(pack, r"\bpalm")


# "No", then the rest of a list: "no artificial colours, flavours & preservatives" is three claims.
_LISTED = r"(?:added|artificial|synthetic|chemical|any|colou?rs?|flavou?rs?|pr\w{2,6}vatives?|msg|soda|maida|pa[lir]m\s*oil|transfat|or|and|nor|no)"
_ABSENT = rf"(?:\bno\b|\bzero\b|\bwithout\b|\b0\s*%)\s*(?:{_LISTED}\b[\s,&/+]*){{0,7}}?"
_ADDITIVE_CLAIMS: tuple[tuple[str, str, str, Callable[[Pack], list[str]], str | None], ...] = (
    ("no preservatives", rf"{_ABSENT}pr\w{{2,6}}vatives?\b|\bpr\w{{2,6}}vatives?\s*free\b", "a preservative", _preservatives, "no_additive"),
    ("no artificial colours", rf"{_ABSENT}(?:artificial|synthetic)\s*(?:flavou?rs?\s*(?:,|&|and|or)\s*)?colou?rs?\b", "a synthetic colour", _colours, "no_additive"),
    ("no added colours", r"(?:\bno\b|\bzero\b|\bwithout\b)\s*(?:added\s*)?colou?rs?\b", "a colour", _any_colour, "no_additive"),
    ("no artificial flavours", rf"{_ABSENT}(?:artificial|synthetic)\s*(?:colou?rs?\s*(?:,|&|and|or)\s*)?flavou?rs?\b", "artificial flavouring",
     lambda pack: _listed(pack, r"artificial[^,]*flavou?r"), "no_additive"),
    ("no added msg", rf"{_ABSENT}(?:msg|mono\s*sodium\s*glutamate)\b|\bmsg\s*free\b", "monosodium glutamate",
     lambda pack: _codes(pack, 621, 621) or _listed(pack, r"monosodium\s*glutamate|\bmsg\b"), "no_additive"),
    ("no palm oil", rf"{_ABSENT}pa[lir]m\s*oil\b|\bpa[lir]m\s*oil\s*free\b", "palm oil", _palm, None),
    ("no maida", rf"{_ABSENT}(?:refined\s*(?:wheat\s*)?flour|maida)\b|\bmaida\s*free\b", "refined wheat flour",
     lambda pack: _listed(pack, r"refined\s*(?:wheat\s*)?flour|\bmaida\b"), None),
    ("gluten free", r"\bgluten\s*free\b|\b(?:no|zero)\s*gluten\b", "a grain with gluten",
     lambda pack: _listed(pack, r"(?<!buck)wheat|maida|\batta\b|semolina|\bsooji\b|barley|\bmalt\b|\brye\b|gluten"), None),
)  # fmt: skip


def _absences(front: str, pack: Pack) -> list[Claim]:
    claims = []
    for kind, pattern, thing, find, rule in _ADDITIVE_CLAIMS:
        match = re.search(pattern, front, re.I)
        if not match:
            continue
        words = _tidy(re.sub(r"(?is)^.+\b(?=(?:no|zero|without)\b)", "", match[0]))
        found = find(pack)
        if not pack.items:
            status, text = Status.UNCLEAR, "The ingredient list was not read."
        elif found:
            status, text = Status.CONFLICT, f"The ingredient list names {thing}: {_and(found)}."
        elif kind == "no added msg" and (natural := _listed(pack, r"yeast\s*extract|hydroly[sz]ed")):
            status, text = Status.FINE_PRINT, f"It is not listed, but {_and(natural)} contains glutamate of its own."
        elif kind == "gluten free":
            # Never reassure someone with an allergy on the strength of a photo.
            status, text = Status.UNCLEAR, "The list that was read names no grain with gluten. That does not prove it."
        else:
            status, text = Status.FITS, f"The ingredient list does not name {thing}."
        claims.append(Claim(words, status, text, rule, kind))
    claims += [replace(claim, kind="no added sugar") for claim in _no_added_sugar(front, pack)]
    claims += [replace(claim, kind="no added salt") for claim in _no_added_salt(front, pack)]
    return claims


_NO_SUGAR = rf"(?:{NO})(?:added\s*(?:refined\s*)?sugars?|refined\s*sugar|sugars?\s*added)\b|\b(?:refined|added)\s*sugar\s*free\b"


def _no_added_sugar(front: str, pack: Pack) -> list[Claim]:
    match = re.search(_NO_SUGAR, front, re.I)
    if not match:
        return []
    words = _tidy(match[0])
    if not pack.items:
        return [Claim(words, Status.UNCLEAR, "The ingredient list was not read.", "no_sugar")]
    sure: list[str] = []
    maybe: list[str] = []
    for item, _ in pack.foods:
        if not is_sugar(item) or re.search(r"\bno\b|free", item.name, re.I):
            continue
        fruit = set(classes(item.name) or ()) & {"fruit concentrate", "malt extract"}
        (maybe if fruit else sure).append(item.name.lower())
    refined_only = "refined" in words.lower() and "added sugar" not in words.lower()
    if sure:
        names = _and(list(dict.fromkeys(sure))[:3])
        plain = [n for n in sure if "sugar" in (classes(n) or ()) and "unrefined" not in n]
        if refined_only and not plain:
            text = f"There is no refined sugar in the list, but {names} is sugar too."
            return [Claim(words, Status.FINE_PRINT, text, "no_sugar")]
        return [Claim(words, Status.CONFLICT, f"The ingredient list names {names}.", "no_sugar")]
    if maybe:
        text = f"The list names {_and(list(dict.fromkeys(maybe))[:3])}, which can add sugar."
        return [Claim(words, Status.FINE_PRINT, text, "no_sugar")]
    sugar = pack.nutrition.get("sugars_g")
    limit = 2.5 if pack.is_liquid else 5.0
    if sugar is not None and sugar > limit:
        unit = "100 ml" if pack.is_liquid else "100 g"
        text = f"No added sugar is listed, but the food itself has {_amount('sugars_g', sugar)} of sugar per {unit}."
        return [Claim(words, Status.FINE_PRINT, text, "no_sugar")]
    return [Claim(words, Status.FITS, "The ingredient list names no added sugar.", "no_sugar")]


def _no_added_salt(front: str, pack: Pack) -> list[Claim]:
    match = re.search(rf"{NO}(?:added\s*salt|salt\s*added)\b", front, re.I)
    if not match:
        return []
    words = _tidy(match[0])
    if not pack.items:
        return [Claim(words, Status.UNCLEAR, "The ingredient list was not read.", "no_salt")]
    salt = [i.name.lower() for i, _ in pack.foods if "salt" in (classes(i.name) or ())]
    if salt:
        return [Claim(words, Status.CONFLICT, f"The ingredient list names {salt[0]}.", "no_salt")]
    return [Claim(words, Status.FITS, "The ingredient list names no salt.", "no_salt")]


# --- an ingredient that the front boasts about ------------------------------------------------------

_BOASTS = (
    r"\b(?:made\s*(?:with|from)|with\s*(?:real|the\s*goodness\s*of|added|natural)?|real|goodness\s*of|power\s*of|enriched\s*with"
    r"|rich\s*(?:in|with)|loaded\s*with|packed\s*with|full\s*of|contains|baked\s*with|crunchy|100\s*%)\s*"
)
# What is worth checking, how it may be written on the front, and the classes of `amounts` that count.
_FOODS: tuple[tuple[str, str, frozenset[str]], ...] = (
    ("oats", r"oats?\b", frozenset({"oats"})),
    ("millets", r"(?:millets?|ragi|jowar|bajra|quinoa|amaranth)\b", frozenset({"millets"})),
    ("almonds", r"(?:almonds?|badam)\b", frozenset({"almonds"})),
    ("cashews", r"(?:cashews?|kaju)\b", frozenset({"cashews"})),
    ("pistachios", r"(?:pistachios?|pista)\b", frozenset({"pistachios"})),
    ("walnuts", r"walnuts?\b", frozenset({"walnuts"})),
    ("hazelnuts", r"hazelnuts?\b", frozenset({"hazelnuts"})),
    ("peanuts", r"peanuts?\b", frozenset({"peanuts"})),
    ("nuts", r"nuts\b", frozenset({"almonds", "cashews", "pistachios", "walnuts", "hazelnuts", "peanuts"})),
    ("honey", r"honey\b", frozenset({"honey"})),
    ("jaggery", r"(?:jaggery|gur)\b", frozenset({"jaggery"})),
    ("milk", r"milk\b(?!\s*choc)", frozenset({"milk", "milk solids", "milk powder"})),
    ("butter", r"butter\b", frozenset({"butter"})),
    ("ghee", r"ghee\b", frozenset({"ghee"})),
    ("cheese", r"cheese\b", frozenset({"cheese"})),
    ("eggs", r"eggs?\b", frozenset({"egg"})),
    ("cocoa", r"cocoa\b", frozenset({"cocoa", "cocoa solids", "dark chocolate"})),
    ("fruit", r"(?:fruits?|mango(?:es)?|oranges?|strawberr(?:y|ies)|blueberr(?:y|ies)|apples?|guava|litchi|pineapple|cranberr(?:y|ies)|berries)\b",
     frozenset({"fruit", "fruit juice", "fruit concentrate", "dried fruit", "raisins"})),
    ("dates", r"dates\b", frozenset({"dates"})),
    ("vegetables", r"(?:vegetables|veggies|spinach|beetroot|carrots?)\b", frozenset({"vegetables", "tomato", "onion", "potato"})),
    ("seeds", r"(?:seeds|chia|flax\s*seeds?|sesame)\b", frozenset({"seeds", "sesame"})),
    ("olive oil", r"olive\s*oil\b", frozenset()),
)  # fmt: skip
SMALL_SHARE = 10.0


def _boasts(front: str, pack: Pack) -> list[Claim]:
    claims = []
    seen: set[str] = set()
    for food, pattern, wanted in _FOODS:
        match = re.search(rf"{_BOASTS}(?:(?!no\b|free\b|love\b)\w+[\s,&]+){{0,2}}?{pattern}", front, re.I)
        match = match or re.search(rf"\bmade\s*with\s*(?:(?!no\b|love\b)\w+[\s,&]+){{0,6}}?{pattern}", front, re.I)
        if not match or (food == "nuts" and seen & wanted):
            continue
        seen |= wanted
        found = _share(match[0], food, wanted, pack)
        if found:
            claims.append(replace(found, kind=food))
    if match := re.search(r"\bmulti\s*-?\s*(?:grain|millet)s?\b", front, re.I):
        found = _grains(match[0], pack)
        if found:
            claims.append(replace(found, kind="multigrain"))
    if match := re.search(
        r"\b(?:100\s*%\s*)?(?:whole\s*(?:wheat|grain)|atta)\b(?!\s*(?:noodles?\s*masala))", front, re.I
    ):
        found = _whole_wheat(match[0], pack)
        if found:
            claims.append(replace(found, kind="whole grain"))
    return claims


def _places(pack: Pack, test: Callable[[Ingredient], bool]) -> tuple[set[int], bool]:
    """Top-level places that match, and whether the food is only a part of something listed there."""
    top = {place for item, place in pack.foods if item is pack.items[place] and test(item)}
    if top:
        return top, False
    return {place for item, place in pack.foods if test(item)}, True


def _share(words: str, food: str, wanted: frozenset[str], pack: Pack) -> Claim | None:
    words = _tidy(words)
    if not pack.items:
        return Claim(words, Status.UNCLEAR, "The ingredient list was not read.", "percentage")

    def is_it(item: Ingredient) -> bool:
        if food == "olive oil":
            return bool(re.search(r"olive\s*oil", item.name, re.I))
        known = classes(item.name)
        if known:
            return bool(set(known) & wanted)
        return bool(re.search(_pattern_of(food), item.name, re.I)) and not re.search(r"flavou?r", item.name, re.I)

    places, inside = _places(pack, is_it)
    if not places:
        named = [i.name for i, _ in pack.foods if re.search(_pattern_of(food), i.name, re.I)]
        flavour = bool(named) and all(re.search(r"flavou?r", name, re.I) for name in named)
        text = (
            f"The list names only a flavour of {food}, not {food}."
            if flavour
            else f"The ingredient list does not name {food}. Check that the list was read in full."
        )
        return Claim(words, Status.CONFLICT if flavour else Status.UNCLEAR, text, "percentage")
    printed = [pack.items[p].percent for p in places]
    exact = [i.percent for i, _ in pack.foods if is_it(i) and i.percent]
    if exact and (inside or all(printed)):
        if inside and pack.items[min(places)].percent is None and len(exact) == 1:
            # "Filling (almonds 40%)" may be 40% of the filling, not of the food.
            text = f"The pack prints {exact[0]:g}% for {food}, inside “{pack.items[min(places)].name.lower()}”."
            return Claim(words, Status.FINE_PRINT, text, "percentage")
        total = sum(exact)
        status = Status.FINE_PRINT if total < SMALL_SHARE else Status.FITS
        only = "only " if status is Status.FINE_PRINT else ""
        text = f"The pack says that {food} {_be(food)} {only}{total:g}% of the food."
        return Claim(words, status, text, "percentage")
    missing = " The pack does not print the exact percentage, or it was not read."
    if pack.recipe is None:
        return Claim(words, Status.UNCLEAR, f"{food.capitalize()} {_be(food)} in the list.{missing}", "percentage")
    low, high = pack.recipe.together(places)
    part = f"The part that holds the {food}" if inside else food.capitalize()
    verb = "is" if inside else _be(food)
    if high < SMALL_SHARE:
        text = f"{part} {verb} at most about {_whole(high)}% of the food, going by the pack.{missing}"
        return Claim(words, Status.FINE_PRINT, text, "percentage")
    text = f"{part} {verb} somewhere between {_whole(low)}% and {_whole(high)}% of the food.{missing}"
    return Claim(words, Status.UNCLEAR, text, "percentage")


def _grains(words: str, pack: Pack) -> Claim | None:
    if not pack.items:
        return Claim(_tidy(words), Status.UNCLEAR, "The ingredient list was not read.")
    others = {"oats", "millets", "barley", "maize", "soya", "pulses", "seeds", "rice", "sesame"}

    def is_other(item: Ingredient) -> bool:
        known = set(classes(item.name) or ())
        return bool(known & others) and "wheat flour" not in known

    places, _ = _places(pack, is_other)
    first = pack.items[0].name.lower()
    if re.search(r"refined|maida", first) or _refined(pack.items[0]):
        start = "The main ingredient is refined wheat flour."
        if not places:
            return Claim(_tidy(words), Status.CONFLICT, f"{start} No other grain was found in the list.")
        if pack.recipe is not None:
            low, high = pack.recipe.together(places)
            text = f"{start} All the other grains together are between {_whole(low)}% and {_whole(high)}% of the food."
            return Claim(_tidy(words), Status.FINE_PRINT, text)
        return Claim(_tidy(words), Status.FINE_PRINT, start)
    if not places:
        return Claim(_tidy(words), Status.UNCLEAR, "No other grain than wheat was found in the list.")
    return Claim(_tidy(words), Status.FITS, f"The list starts with {first} and names other grains.")


def _refined(item: Ingredient) -> bool:
    return any(re.search(r"maida|refined\s*(?:wheat\s*)?flour", part.name, re.I) for part in item.parts[:1])


def _whole_wheat(words: str, pack: Pack) -> Claim | None:
    words = _tidy(words)
    if not pack.items:
        return Claim(words, Status.UNCLEAR, "The ingredient list was not read.")
    refined, _ = _places(pack, lambda i: bool(re.search(r"maida|refined\s*(?:wheat\s*)?flour", i.name, re.I)))
    whole, _ = _places(pack, lambda i: bool(re.search(r"whole|\batta\b|\boats?\b|millet|ragi|jowar", i.name, re.I)))
    if not refined:
        if not whole:
            return Claim(words, Status.UNCLEAR, "No whole grain flour was found in the list.")
        return Claim(words, Status.FITS, "The list names whole grain flour and no refined flour.")
    if not whole:
        return Claim(words, Status.CONFLICT, "The list names refined wheat flour and no whole grain flour.")
    more = "more" if min(refined) < min(whole) else "less"
    text = f"The list also names refined wheat flour (maida), and there is {more} of it than of the whole grain."
    return Claim(words, Status.CONFLICT if words.startswith("100") else Status.FINE_PRINT, text)


def _pattern_of(food: str) -> str:
    return next(rf"\b{pattern}" for name, pattern, _ in _FOODS if name == food)


def _be(food: str) -> str:
    return "are" if food.endswith("s") else "is"


# --- "natural" and "pure" ---------------------------------------------------------------------------


def _pure(front: str, pack: Pack) -> list[Claim]:
    match = re.search(
        r"\b(?:100\s*%\s*(?:natural|pure)|all\s*natural)\b(?!\s*(?:veg|flavou?r|colou?r|ingredients))", front, re.I
    )
    if not match or not pack.items:
        return []
    count = len(pack.items)
    words = _tidy(match[0])
    added = _preservatives(pack) or _colours(pack) or [f"INS {a.code}" for a in find_additives(pack.text)][:3]
    rule = "FSSAI keeps this word for a single food with nothing added."
    if count > 1 and added:
        text = f"{rule} The list has {count} ingredients, with {_and(added)}."
        return [Claim(words, Status.CONFLICT, text, "words", "natural")]
    if count > 1:
        text = f"{rule} The list has {count} ingredients."
        return [Claim(words, Status.FINE_PRINT, text, "words", "natural")]
    return [Claim(words, Status.FITS, "The list has one ingredient.", "words", "natural")]


def _whole(value: float) -> str:
    return "0" if value < 0.05 else f"{value:.1f}" if value < 1 else f"{value:.0f}"


def _tidy(words: str) -> str:
    return re.sub(r"\s+", " ", words).strip(" .,:;")


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _all(front: str, pack: Pack) -> list[Claim]:
    return _nutrients(front, pack) + _absences(front, pack) + _boasts(front, pack) + _pure(front, pack)


def check_claims(front: str, pack: Pack) -> list[Claim]:
    """Every claim that was recognised in the text of the front, with the ones to look at first."""
    rows = re.sub(r"\s*\n\s*", " . ", re.sub(r"[ \t|*•]+", " ", front.strip()))
    claims = _all(rows, pack)
    # A claim may be printed over several rows, but words of two different claims can meet there too.
    known = {claim.kind for claim in claims}
    for claim in _all(re.sub(r"[\s|*•]+", " ", front), pack):
        if claim.kind in known:
            continue
        if claim.status is Status.CONFLICT:
            text = f"These words are on different lines, so check that they belong together. If so: {claim.text}"
            claim = replace(claim, status=Status.UNCLEAR, text=text)
        claims.append(claim)
    order = list(Status)
    return sorted(claims, key=lambda claim: order.index(claim.status))
