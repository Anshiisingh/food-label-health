"""Find allergens, sugars and additives in the text of an ingredient list.

A missed allergen can hurt someone, so everything here leans towards warning too often: the whole
text is searched and not only the list, near-misses of allergen names count, and nothing is ever
reported as "free from". The caller must show `CAUTION` whenever no allergen was found.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from .additives import (
    ADDITIVES,
    CHILD_WARNING_COLOURS,
    EGG,
    PHENYLALANINE,
    PHOSPHATES,
    SULPHITES,
    SWEETENERS,
)
from .advice import Condition, Goal


class Allergen(StrEnum):
    """The groups that must be declared in India, and the EU's extra ones."""

    GLUTEN = "gluten"
    MILK = "milk"
    EGG = "egg"
    FISH = "fish"
    CRUSTACEANS = "crustaceans"
    PEANUT = "peanut"
    TREE_NUTS = "tree_nuts"
    SOY = "soy"
    SULPHITES = "sulphites"
    MUSTARD = "mustard"
    SESAME = "sesame"
    CELERY = "celery"
    LUPIN = "lupin"
    MOLLUSCS = "molluscs"


Tone = Literal["bad", "caution", "unknown", "none"]


class Presence(StrEnum):
    CONTAINS = "contains"
    MAY_CONTAIN = "may_contain"  # the pack warns about traces or a shared factory
    POSSIBLE = "possible"  # an ingredient that is often, not always, made from the allergen


# OCR drops spaces, so long and distinctive names are matched inside longer words too.
_TERMS: dict[Allergen, str] = {
    Allergen.GLUTEN: r"(?:all|multi)[\s-]*purpose\s*flour|refined\s*flour"
    r"|(?<!buck)wheat|\bmaida\b|\bat+a\b|\bsoo?ji\b|semolina|\brava\b|\bdalia\b|barley|\brye\b"
    r"|\boats?\b|oatmeal|\bmalt(?:ed)?\b|malt\s*extract|gluten|\bspelt\b|\bdurum\b|triticale|\bseitan\b|bread\s*crumbs?|vermicelli",
    Allergen.MILK: r"milk|\bm[il1|]{1,2}k\b|butter|\bghee\b|cheese|\bcurd\b|yogh?urt|\bdahi\b|paneer|\bwhey\b|casein"
    r"|lactose|\bkhoy?a\b|\bkhova\b|\bmawa\b|dairy|\bcream\b|\bchh?ena\b|\bchhana\b|lactalbumin",
    Allergen.EGG: r"\beggs?\b|\begg\s*(?:white|yolk|powder)|albumen|ovalbumin|mayonnaise|lysozyme",
    Allergen.FISH: r"\bfish(?:es)?\b|anchov|\btuna\b|salmon|sardine|mackerel|\bsurimi\b|\bcod\b|isinglass",
    Allergen.CRUSTACEANS: r"crustacean|shrimp|prawn|\bcrabs?\b|lobster|\bkrill\b|crayfish|shell\s*fish",
    Allergen.PEANUT: r"peanut|pea\s*nut|groun\s*d?\s*nut|\barachis\b|moongphali|mungfali",
    Allergen.TREE_NUTS: r"almond|\bbadam\b|cashew|\bkaju\b|walnut|\bakhrot\b|pistach|\bpistas?\b|hazel\s*nut"
    r"|\bpecans?\b|macadamia|brazil\s*nut|tree\s*nut|\bpine\s*nuts?\b|\bnuts?\b|\bpraline\b|\bmarzipan\b",
    Allergen.SOY: r"\bsoy|soya|soy\s*bean|\btofu\b|\bedamame\b|\bmiso\b|\btempeh?\b",
    Allergen.SULPHITES: r"sul(?:ph|f)it(?:e|ing)|sul(?:ph|f)ur\s*dioxide",
    Allergen.MUSTARD: r"mustard|\bsarson\b|\brai\b",
    Allergen.SESAME: r"sesame|\btil\b|white\s*till?\b|gingelly|\btahini\b",
    Allergen.CELERY: r"\bcelery\b|celeriac",
    Allergen.LUPIN: r"\blupine?s?\b",
    Allergen.MOLLUSCS: r"mollus[ck]|oyster|\bsquids?\b|mussel|\bclams?\b|octopus|scallop",
}
_PATTERNS = {allergen: re.compile(pattern, re.I) for allergen, pattern in _TERMS.items()}

# Words that turn a match into something else: "coconut milk", "cocoa butter", "water chestnut".
_PLANT_MILK = re.compile(r"(?:coconut|soya?|soy\s*bean|almond|oat|rice|cashew|plant)[\s-]*$", re.I)
_PLANT_BUTTER = re.compile(r"(?:cocoa|coco|shea|kokum|mango|peanut|nut|almond|cashew|body)[\s-]*$", re.I)
_NOT_NUT = re.compile(
    r"(?:coco|coconut|pea|ground?|groun|nutmeg|dough|chest|betel|areca|fox|tiger|water\s*chest|lotus)[\s-]*$", re.I
)
_SERVED_WITH = re.compile(r"(?:\d+\s*m[l1i]|cup|glass|skimmed|toned|cow'?s?|with|hot|cold|add|of)[\s-]*$", re.I)

# "No milk", "without added nuts", "free from gluten" and "egg-free", but nothing looser than that.
_DENIED_BEFORE = re.compile(
    r"(?:\bno|\bwithout|\bzero|\bfree\s*(?:from|of)|\bnot\s+contain|n't\s+contain)\s*(?:any\s+|added\s+)*$", re.I
)
_DENIED_AFTER = re.compile(r"^(?:s|en)?[\s-]*free\b(?!\s*from)", re.I)

_TRACES = re.compile(
    r"\bma[yv]?\s*(?:also\s*)?conta[il1]ns?|\btraces?\b|\bfac[il1]+[il1]?ty\b|\bshared\b|\bsame\s*(?:line|plant|machinery|equipment)"
    r"|\b(?:also|that)\s*(?:process|handle|produce|manufacture|pack)|process(?:ed|es)?\s*(?:on|in|under)\b"
    r"|\bmachinery\b|\bequipments?\b",
    re.I,
)
_STATEMENT = re.compile(rf"\bconta[il1]?ns?\b|\ballerg[a-z]*|{_TRACES.pattern}", re.I)
_STATEMENT_END = re.compile(
    r"[.;](?!\d)|\n\n|(?<!may )(?<!may\n)\bconta[il1]?ns\b|\bingredients?\b|\ballerg|\bnutrition|\bstor(?:e|age)\b"
    r"|\bmanufactured\s*(?:by|&)|\bmarketed\b|\bbest\s*before\b|\bnet\s*(?:w|q)",
    re.I,
)

_FUZZY = {
    "wheat": Allergen.GLUTEN, "barley": Allergen.GLUTEN, "gluten": Allergen.GLUTEN,
    "almond": Allergen.TREE_NUTS, "almonds": Allergen.TREE_NUTS, "cashew": Allergen.TREE_NUTS,
    "cashews": Allergen.TREE_NUTS, "walnut": Allergen.TREE_NUTS, "walnuts": Allergen.TREE_NUTS,
    "peanut": Allergen.PEANUT, "peanuts": Allergen.PEANUT, "groundnut": Allergen.PEANUT,
    "groundnuts": Allergen.PEANUT, "sesame": Allergen.SESAME, "mustard": Allergen.MUSTARD,
    "soyabean": Allergen.SOY, "soybean": Allergen.SOY, "sulphite": Allergen.SULPHITES,
    "sulphites": Allergen.SULPHITES, "lactose": Allergen.MILK,
}  # fmt: skip
# In "contains ..." and "may contain ..." sentences nearly every word is an allergen, so there the
# short names are matched loosely as well.
_FUZZY_STATED = _FUZZY | {
    "milk": Allergen.MILK, "soya": Allergen.SOY, "nuts": Allergen.TREE_NUTS, "eggs": Allergen.EGG,
    "fish": Allergen.FISH,
}  # fmt: skip
_NOT_FUZZY = {
    "soda", "mill", "mild", "silk", "dish", "wish", "cuts", "custard", "cheat", "heat", "great", "treat",
    "barely", "lactase", "sulphate", "sulphates", "sulfate", "sulfates",
}  # fmt: skip

_POSSIBLE = (
    (re.compile(r"hydroly[sz]ed\s*(?:vegetable|plant)", re.I), (Allergen.SOY, Allergen.GLUTEN)),
    (re.compile(r"\blecithins?\b|(?:INS|E)[\s-]*322", re.I), (Allergen.SOY,)),
    (re.compile(r"\bvegetable\s*protein\b", re.I), (Allergen.SOY,)),
)

# Names for sugar on ingredient lists (Harvard, The Nutrition Source), plus ones common in India.
# "Hidden" ones do not have the word sugar in them.
_SUGARS = {
    "sugar": r"(?<!no added )(?<!no )\bsugars?\b(?!\s*(?:free|alcohol))",
    "jaggery": r"\bjaggery\b|\bgur\b",
    "honey": r"\bhoney\b",
    "glucose or glucose syrup": r"glucose(?!\s*oxidase)|\bdextrose\b",
    "fructose": r"(?<!oligo)fructose(?!\s*oligo)|\bHFCS\b",
    "invert syrup": r"\binvert(?:ed)?\s*(?:sugar\s*)?syrup|\binvert(?:ed)?\s*sugar",
    "maltose or malt syrup": r"\bmaltose\b|\bmalt\s*syrup",
    "golden syrup": r"golden\s*syrup",
    "corn syrup": r"corn\s*syrup|corn\s*sweetener",
    "maple, date or rice syrup": r"(?:maple|date|rice|agave|malt)\s*(?:syrup|nectar)",
    "molasses": r"molasses|\btreacle\b",
    "sucrose": r"\bsucrose\b",
    "fruit juice concentrate": r"juice\s*concentrate|concentrated\s*(?:\w+\s*){0,3}juice",
    "cane juice": r"cane\s*juice",
    "condensed milk (sweetened)": r"sweetened\s*condensed",
}
_SUGAR_RES = {name: re.compile(pattern, re.I) for name, pattern in _SUGARS.items()}
HIDDEN = set(_SUGARS) - {"sugar"}

_CODE = r"\d{3,4}\s?[a-f]?(?![\d%])\s*(?:\([^()\d]{0,4}\))?"
_CODES_RE = re.compile(
    rf"\b(?:T?[I1l]?NS|IN5|IN(?=-)|E|(?:colou?rs?|preservatives?|emulsifiers?|stabili[sz]ers?|thickeners?|regulators?|antioxidants?"
    rf"|agents?|sweeteners?|enhancers?|improvers?|humectants?))\s*[-:.({{\[]*\s*"
    rf"({_CODE}(?:\s*(?:,|&|and|/|\+)\s*(?:T?[I1l]?NS|E)?[\s.-]*{_CODE})*)",
    re.I,
)
# A bare list of codes in brackets, for when the word before it was misread: "Thikners (508 & 412)".
_BRACKETED_RE = re.compile(rf"(?<=[a-z])\s*[\[({{]\s*({_CODE}(?:\s*(?:,|&|and)\s*{_CODE})*)\s*[\])}}]", re.I)
_HYDROGENATED = re.compile(r"(?<!non[\s-])(?<!un)hydrogenated", re.I)
_HEADING = re.compile(r"\b[il1]?ngr[eé]d[il1]?[a-z]{2,6}(?![a-z])|\bingredients", re.I)
_FOOD_WORDS = re.compile(
    r"salt|sugar|\boil\b|powder|flour|spice|water|milk|starch|solids|flavour|acidity|emulsifier|preservative|\bfat\b"
    r"|butter|cocoa|glucose|extract|syrup|maida|rice|wheat|maltodextrin",
    re.I,
)
_LIST_END = re.compile(
    r"\ballerg|\bcontains?\s*(?:permitted|added|wheat|milk|soy|nut)|\bmay\s*contain|\bnutri(?:tion|ent)|\bstor(?:e|age)\b"
    r"|\bcalories\b|\benergy\b|\brda\b|\bof\s*which\b|\btotal\s*(?:carb|sugar|fat)|\b(?:lic|batch)\b|\bmanufactured|\bmarketed|\bmfd|\bnet\s*(?:w|q)|\bbest\s*before|\bserving",
    re.I,
)

SOURCES = {
    "fssai": (
        "FSSAI, Labelling and Display Regulations 2020",
        "https://www.fssai.gov.in/upload/uploadfiles/files/Compendium_Labelling_Display_04_01_2022.pdf",
    ),
    "colours": (
        "UK government, Food additives",
        "https://www.gov.uk/government/publications/food-additives/food-additives",
    ),
    "sweeteners": (
        "WHO, Guideline on non-sugar sweeteners (2023)",
        "https://www.who.int/news/item/15-05-2023-who-advises-not-to-use-non-sugar-sweeteners-for-weight-control-in-newly-released-guideline",
    ),
    "phosphates": (
        "National Kidney Foundation, Phosphorus and your CKD diet",
        "https://www.kidney.org/kidney-topics/phosphorus-and-your-ckd-diet",
    ),
    "sugar": (
        "Harvard T.H. Chan School of Public Health, Added sugar",
        "https://nutritionsource.hsph.harvard.edu/carbohydrates/added-sugar/",
    ),
    "trans": ("WHO, Healthy diet fact sheet", "https://www.who.int/news-room/fact-sheets/detail/healthy-diet"),
}

NAMES = {allergen: allergen.value.replace("_", " ") for allergen in Allergen} | {
    Allergen.GLUTEN: "wheat or gluten",
    Allergen.SOY: "soya",
}

CAUTION = (
    "This check can miss things, and a photo may not show the whole pack. If you have an allergy, "
    "always read the pack yourself before you eat."
)


@dataclass(frozen=True)
class AllergenFinding:
    allergen: Allergen
    presence: Presence
    seen_as: str  # the words on the pack, so that a person can check them


@dataclass(frozen=True)
class Additive:
    code: str
    name: str


@dataclass(frozen=True)
class Note:
    tone: str  # "bad", "caution" or "info"
    text: str
    source: str


@dataclass
class IngredientReport:
    allergens: list[AllergenFinding] = field(default_factory=list)
    sugars: list[str] = field(default_factory=list)
    additives: list[Additive] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    list_found: bool = False


def _spans(opening: re.Pattern[str], text: str) -> list[tuple[int, int]]:
    """Sentences that begin with `opening`."""
    spans = []
    for match in opening.finditer(text):
        end = _STATEMENT_END.search(text, match.end())
        spans.append((match.start(), min(end.start() if end else len(text), match.end() + 250)))
    return spans


def _is_other_food(allergen: Allergen, word: str, before: str) -> bool:
    if allergen is Allergen.MILK:
        if word.startswith("butter"):
            return bool(_PLANT_BUTTER.search(before))
        return bool(_PLANT_MILK.search(before)) or bool(
            re.search(r"\d\s*m[l1i]?\b\W*(?:(?!contain)\w+\W+){0,2}$", before, re.I)  # "serve with 200 ml skimmed milk"
        )
    if allergen is Allergen.TREE_NUTS and word in {"nut", "nuts"}:
        return bool(_NOT_NUT.search(before))
    return False


def _find(text: str) -> list[tuple[Allergen, int, str]]:
    found = []
    for allergen, pattern in _PATTERNS.items():
        for match in pattern.finditer(text):
            before = text[max(0, match.start() - 40) : match.start()]
            if _DENIED_BEFORE.search(before) or _DENIED_AFTER.search(text[match.end() : match.end() + 12]):
                continue
            if not _is_other_food(allergen, match[0].lower(), before):
                found.append((allergen, match.start(), match[0]))
    statements = _spans(_STATEMENT, text)
    for match in re.finditer(r"[a-z]{3,}", text, re.I):
        word = match[0].lower()
        if word in _NOT_FUZZY or any(p.search(word) for p in _PATTERNS.values()):
            continue
        stated = any(start <= match.start() < end for start, end in statements)
        for name, allergen in (_FUZZY_STATED if stated else _FUZZY).items():
            if _one_letter_off(word, name):
                found.append((allergen, match.start(), match[0]))
                break
    return found


def _one_letter_off(a: str, b: str) -> bool:
    """True when one letter was misread, added or lost."""
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1 :] == b[i + 1 :] or a[i + 1 :] == b[i:] or a[i:] == b[i + 1 :]


def find_allergens(text: str) -> list[AllergenFinding]:
    traces = _spans(_TRACES, text)
    best: dict[Allergen, AllergenFinding] = {}
    for allergen, position, seen in sorted(_find(text), key=lambda item: item[1]):
        in_traces = any(start <= position < end for start, end in traces)
        presence = Presence.MAY_CONTAIN if in_traces else Presence.CONTAINS
        known = best.get(allergen)
        if known is None or (known.presence is Presence.MAY_CONTAIN and presence is Presence.CONTAINS):
            best[allergen] = AllergenFinding(allergen, presence, " ".join(seen.split()))
    codes = {re.sub(r"\D", "", a.code): a for a in find_additives(text)}
    for allergen, numbers in ((Allergen.SULPHITES, SULPHITES), (Allergen.EGG, EGG)):
        hit = next((codes[n] for n in sorted(numbers) if n in codes), None)
        if hit and (allergen not in best or best[allergen].presence is not Presence.CONTAINS):
            best[allergen] = AllergenFinding(allergen, Presence.CONTAINS, f"INS {hit.code} ({hit.name})")
    for pattern, allergens in _POSSIBLE:
        match = pattern.search(text)
        for allergen in allergens if match else ():
            if match and (allergen not in best or best[allergen].presence is Presence.MAY_CONTAIN):
                best[allergen] = AllergenFinding(allergen, Presence.POSSIBLE, " ".join(match[0].split()))
    order = list(Presence)
    return sorted(best.values(), key=lambda f: (order.index(f.presence), list(Allergen).index(f.allergen)))


def _tidy_codes(text: str) -> str:
    """Undo common misreadings: "15Od" for 150d, "INS 33g" for INS 339 and an accent on INS."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    plain = re.sub(r"(?<=NS )[\dgqoO]{3}(?=\W)", lambda m: re.sub("[gq]", "9", m[0]), plain)
    return re.sub(r"(?<=\d)[oO](?=[\da-f]?\b)", "0", plain)


def find_additives(text: str) -> list[Additive]:
    found: dict[str, Additive] = {}
    text = _tidy_codes(text)
    groups = [(m.start(), m[1]) for m in _CODES_RE.finditer(text)]
    groups += [(m.start(), m[1]) for m in _BRACKETED_RE.finditer(text) if not re.match(r"[1-9]00\W*$", m[1])]
    for _, group in sorted(groups):
        for match in re.finditer(r"(\d{3,4})\s?([a-f](?![a-z]))?", group, re.I):
            letter = (match[2] or "").lower()
            code = match[1] + letter if match[1] + letter in ADDITIVES else match[1]
            name = ADDITIVES.get(code)
            if match[1] in EGG:
                name = "lysozyme (from egg)"
            if name:
                found.setdefault(code, Additive(code, name))
    return list(found.values())


def ingredient_list(text: str) -> str:
    """The part of the text that lists ingredients, or "" when there is none."""
    after_heading = [text[heading.end() : heading.end() + 1200] for heading in _HEADING.finditer(text)]
    # The heading may be lost or stand apart from its list, so any paragraph can be the list too.
    for candidates, least in ((after_heading, 2), (text.split("\n\n"), 3), (after_heading, 0)):
        parts = [_until_list_ends(part) for part in candidates]
        best = max(parts, key=lambda part: len(_FOOD_WORDS.findall(part)), default="")
        if best and len(_FOOD_WORDS.findall(best)) >= least:
            return best
    return ""


def _until_list_ends(text: str) -> str:
    text = text.strip(" :-\n")
    end = _LIST_END.search(text, 3)
    return (text[: end.start()] if end else text).strip()


def find_sugars(listed: str) -> list[str]:
    """Kinds of sugar, in the order in which they are listed."""
    first = {name: match.start() for name, p in _SUGAR_RES.items() if (match := p.search(listed))}
    invert = _SUGAR_RES["invert syrup"].search(listed)
    if invert and "sugar" in first and not _SUGAR_RES["sugar"].search(_SUGAR_RES["invert syrup"].sub(" ", listed)):
        del first["sugar"]
    return sorted(first, key=lambda name: first[name])


def _leading_sugar(listed: str) -> bool:
    """Is sugar one of the first two ingredients? Lists run from most to least by weight."""
    outer = re.sub(r"[\[({][^\])}]*[\])}]?", " ", listed)
    return any(p.search(item) for item in outer.split(",")[:2] for p in _SUGAR_RES.values())


def verdict(report: IngredientReport, allergies: frozenset[Allergen]) -> tuple[Tone, str]:
    """A tone and one sentence about the person's own allergies. It never says that a food is safe."""
    if not allergies:
        return "none", ""
    mine: dict[Presence, list[str]] = {presence: [] for presence in Presence}
    for finding in report.allergens:
        if finding.allergen in allergies:
            mine[finding.presence].append(NAMES[finding.allergen])
    if mine[Presence.CONTAINS]:
        others = mine[Presence.MAY_CONTAIN] + mine[Presence.POSSIBLE]
        also = f" It may also contain {_and(others)}." if others else ""
        return "bad", f"Do not eat this. It contains {_and(mine[Presence.CONTAINS])}.{also}"
    if mine[Presence.MAY_CONTAIN]:
        others = mine[Presence.MAY_CONTAIN] + mine[Presence.POSSIBLE]
        return "bad", f"Avoid this. It may contain {_and(others)}."
    if mine[Presence.POSSIBLE]:
        return "caution", f"This may be made with {_and(mine[Presence.POSSIBLE])}. Ask the maker before you eat it."
    names = _and([NAMES[a] for a in Allergen if a in allergies], "or")
    return (
        "unknown",
        f"This text does not mention {names}. That does not prove there is none, so read the pack yourself.",
    )


def _and(names: list[str], word: str = "and") -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {word} {names[-1]}"


def analyse(
    text: str,
    allergies: frozenset[Allergen] = frozenset(),
    conditions: frozenset[Condition] = frozenset(),
    goal: Goal = Goal.MAINTAIN,
) -> IngredientReport:
    """Everything worth telling this person about an ingredient list."""
    listed = ingredient_list(text)
    report = IngredientReport(
        allergens=find_allergens(text),
        sugars=find_sugars(listed),
        additives=find_additives(text),
        list_found=listed.count(",") >= 2,
    )
    # The person's own allergies come first.
    report.allergens.sort(key=lambda f: f.allergen not in allergies)
    codes = {re.sub(r"\D", "", a.code): a.name for a in report.additives}
    note = report.notes.append

    if report.sugars:
        names = ", ".join(report.sugars)
        watch = Condition.DIABETES in conditions or goal is Goal.LOSE_WEIGHT
        hidden = [s for s in report.sugars if s in HIDDEN]
        if _leading_sugar(listed):
            note(Note("bad" if watch else "caution", f"Sugar is one of the two main ingredients ({names}).", "sugar"))
        elif len(report.sugars) > 1:
            note(Note("caution", f"Sugar appears under {len(report.sugars)} names: {names}.", "sugar"))
        elif hidden and watch:
            note(Note("caution", f"Contains {hidden[0]}, which is a form of sugar.", "sugar"))
    if _HYDROGENATED.search(text):
        note(Note("caution", "Contains hydrogenated fat, which can be a source of trans fat.", "trans"))
    colours = [codes[c] for c in sorted(CHILD_WARNING_COLOURS & codes.keys())]
    if colours:
        note(
            Note(
                "caution",
                f"Colours: {', '.join(colours)}. In the UK these need the warning "
                '"may have an adverse effect on activity and attention in children".',
                "colours",
            )
        )
    sweet = [codes[c] for c in sorted(SWEETENERS & codes.keys())]
    sweet += [
        w
        for w in ("aspartame", "sucralose", "acesulfame", "saccharin", "stevia", "neotame")
        if re.search(w, text, re.I) and not any(w in s.lower() for s in sweet)
    ]
    if sweet and Condition.DIABETES not in conditions:  # the WHO advice leaves out people with diabetes
        tone = "caution" if goal is Goal.LOSE_WEIGHT else "info"
        note(
            Note(
                tone, f"Sweeteners: {', '.join(sweet)}. The WHO advises against them for weight control.", "sweeteners"
            )
        )
    if PHENYLALANINE & codes.keys() or re.search(r"\baspartame", text, re.I):
        note(Note("caution", "Contains aspartame. People with phenylketonuria (PKU) must avoid it.", "colours"))
    phosphates = [codes[c] for c in sorted(PHOSPHATES & codes.keys())]
    if Condition.KIDNEY_DISEASE in conditions and (phosphates or re.search(r"phosph(?:ate|oric)", text, re.I)):
        listed_names = f" ({', '.join(phosphates)})" if phosphates else ""
        note(
            Note(
                "bad",
                f"Contains added phosphate{listed_names}. The body absorbs it fully, "
                "which matters when kidneys do not work well.",
                "phosphates",
            )
        )
    return report
