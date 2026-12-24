"""Work out how much of each ingredient a pack can contain at least and at most.

A pack lists its ingredients from most to least by weight, prints a few percentages, and has a
nutrition table. Each of these rules out some recipes. All of them are linear in the shares of the
ingredients, so a linear program finds the smallest and the largest share that is still possible:

* the shares add up to 100% and never increase down the list;
* the protein, fat, sugar ... in the ingredients must add up to the nutrition table;
* a food can only lose the water that its ingredients brought.

The same program answers questions about groups, such as "do all sugars together weigh more than the
first ingredient?". An ingredient that is not in the composition table gets no nutrition limits at all,
so the ranges stay honest and just become wider.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.optimize import linprog

from .recipe import Ingredient

NUTRIENTS = (
    "protein_g", "fat_g", "saturated_fat_g", "carbohydrate_g", "sugars_g", "fibre_g", "sodium_mg", "added_sugars_g",
)  # fmt: skip
WATER = len(NUTRIENTS)  # the last column of a composition range

SUGARS = frozenset(
    {"sugar", "dextrose", "glucose syrup", "invert syrup", "honey", "jaggery", "malt extract", "fruit concentrate"}
)
_CONDENSED = "condensed milk"

# Checked in this order. A match is cut out of the name, so "cocoa butter" is never also "butter".
_CLASSES: tuple[tuple[str, str], ...] = (
    ("vegetable oil", r"bakery\s*shortening|(?:(?:edible|refined|hydrogenated|interesterified|fractionated|vegetable|palm|frying)\s*)*"
     r"(?:palm\s*(?:&|and)\s*palmolein|vegetable|palm(?:\s*kernel)?|palmolein(?:e)?|sunflower|(?:rice|corn|soya?|cotton)\s*(?:bran|bean|seed)?|cottonseed|ground\s*nut|peanut|mustard"
     r"|coconut|olive|sesame|canola|rapeseed|soya?bean|edible|refined|cooking)\s*(?:oils?|fats?)(?:\s*solids)?|palmolein|vanaspati|margarine|\boils?\b"),
    ("cocoa butter", r"coco?a?\s*butter"),
    ("peanuts", r"(?:pea|ground)\s*nuts?(?:\s*(?:butter|paste))?"),
    ("almonds", r"almonds?|badam"),
    ("cashews", r"cashews?(?:\s*nuts?)?|kaju"),
    ("pistachios", r"pistachios?(?:\s*nuts?)?|pista"),
    ("walnuts", r"walnuts?|akhrot"),
    ("hazelnuts", r"hazel\s*nuts?(?:\s*paste)?"),
    ("condensed milk", r"(?:sweetened\s*)?condensed\s*milk"),
    ("whey powder", r"whey\s*(?:powder|solids?)|sweet\s*whey"),
    ("protein concentrate", r"(?:whey|soya?|milk|pea|wheat|rice|vegetable)?\s*protein\s*(?:concentrates?|isolates?)|(?:calcium|sodium)\s*caseinate|casein"),
    ("hydrolysed protein", r"hydroly[sz]ed\s*(?:vegetable|plant|soya?|ground\s*nut|wheat|corn|maize)\s*proteins?"),
    ("coconut", r"coconut(?:\s*milk)?(?:\s*powder)?|copra"),
    ("milk powder", r"(?:skimm?(?:ed)?|whole|full\s*cream|dried|dairy)\s*milk\s*(?:powder|solids?)|milk\s*powder|dairy\s*whitener"),
    ("milk solids", r"milk\s*solids?(?:\s*(?:not|non)\s*fat)?|milk\s*products?"),
    ("milk", r"(?:(?:toned|double\s*toned|standardi[sz]ed|skimm?(?:ed)?|cow|buffalo|whole|fresh|pasteuri[sz]ed)\s*)*milk"),
    ("curd", r"curd|yogh?urt|dahi"),
    ("paneer or khoya", r"paneer|khoy?a|khova|mawa|chh?ena"),
    ("cheese", r"cheese"),
    ("cream", r"\bcream"),
    ("ghee", r"ghee|clarified\s*butter|butter\s*oil|anhydrous\s*milk\s*fat|milk\s*fat"),
    ("butter", r"butter"),
    ("dark chocolate", r"dark\s*(?:choco(?:late)?|compound)(?:\s*chips)?|choco\s*(?:late)?\s*chips"),
    ("milk chocolate", r"milk\s*choco(?:late)?"),
    ("chocolate", r"choco(?:late)?"),
    ("cocoa solids", r"coco?a\s*(?:solids?|mass|liquor|paste)|cacao"),
    ("cocoa", r"coco?a(?:\s*powder)?"),
    ("maltodextrin", r"malto\s*dextrine?s?"),
    ("malt extract", r"(?:barley\s*)?malt(?:ed)?\s*(?:barley\s*)?extracts?|cereal\s*extracts?"),
    ("dextrose", r"dextrose(?:\s*(?:monohydrate|anhydrous))?|glucose\s*powder|fructose(?!\s*(?:syrup|oligo))"),
    ("glucose syrup", r"liquid\s*glucose|(?:high\s*)?(?:glucose|corn|maltose|fructose|rice)\s*(?:fructose\s*|corn\s*)?syrup(?:\s*solids)?|liquid\s*sugar|glucose"),
    ("invert syrup", r"invert(?:ed)?\s*(?:sugar\s*)?(?:s[yt]r[un][pf]e?)?(?:\s*sugar)?|sugar\s*syrup|golden\s*syrup"),
    ("honey", r"(?:multi\s*floral\s*)?honey"),
    ("jaggery", r"jaggery(?:\s*syrup)?|\bgur\b|molasses|brown\s*sugar"),
    ("sugar", r"(?:cane|refined|icing|powdered|pulveri[sz]ed|raw|crystal|white)?\s*sugars?(?:\s*powder)?|sucrose"),
    ("glycerin", r"glycerine?|glycerol"),
    ("polyol", r"(?:sorb|malt|erythr|xyl|mann|lact)itol(?:\s*syrup)?|isomalt"),
    ("polydextrose or fibre", r"poly\s*dextrose|inulin|(?:fructo?\s*)?-?\s*oligo\s*(?:fructose|saccharides?)|(?:soluble|dietary|wheat|corn|oat|soluble\s*corn)\s*fib(?:re|er)"),
    ("salt", r"(?:(?:\w{0,3}[o0]di[sz]ed|common|black|rock|pink|himalayan|sea|table|edible|sendha)\s*)*\bsalt\b|sodium\s*chloride"),
    ("wheat gluten", r"(?:vital\s*)?(?:wheat\s*)?gluten"),
    ("starch", r"(?:(?:modified|edible|corn|maize|potato|tapioca|wheat|resistant)\s*)*starch(?:es)?|corn\s*flour(?=\s*starch)|cornflour"),
    ("wheat bran", r"wheat\s*bran"),
    ("wheat germ", r"wheat\s*germ"),
    ("millets", r"(?:(?:ragi|jowar|bajra|finger|pearl|foxtail|little|kodo|barnyard|sorghum)\s*)*millets?|ragi|jowar|bajra|jawar|sorghum|quinoa|amaranth|samai|kodo|foxtail|rajgira|buckwheat|kuttu|\brye"),
    ("oats", r"(?:rolled\s*|whole\s*grain\s*)?oats?(?:\s*meal)?"),
    ("barley", r"(?:malted\s*)?barley|\bmalt\b"),
    ("rice", r"rice\s*crisp(?:s|y|ies)|\brice|\bpoha\b|murmura|(?:flattened\s*)?paddy"),
    ("maize", r"maize|corn"),
    ("wheat flour", r"(?:(?:refined|whole)\s*)?wheat|maida|\batta\b|semolina|\bs[ou]o?ji\b|\brava\b|all\s*purpose|\bdalia\b|refined\s*flour"),
    ("soya", r"soya?\s*(?:beans?)?"),
    ("pulses", r"(?:(?:bengal|green|black|red|horse|split|white|kabuli)\s*)*gram(?:\s*(?:pulse|dal|dhal))?|besan|chick\s*peas?|lentils?|(?:\b(?:moong|mung|urad|urd|toor|tur|arhar|masoor|masur|chana|channa|moth|kabuli)\b\s*)+"
     r"(?:dal|dhal|beans?)?|tepary\s*beans?|dew\s*beans?|black\s*matpe|kidney\s*beans?|rajma|\bdals?\b|pulses?"),
    ("green peas", r"green\s*peas?|\bpeas?\b"),
    ("potato", r"potato(?:es)?"),
    ("sago", r"sago|sabudana|tapioca"),
    ("lotus seeds", r"makhana|fox\s*nuts?|lotus\s*seeds?"),
    ("raisins", r"raisins?|black\s*currants?|kishmish"),
    ("dates", r"dates?(?!\s*(?:s?\s*syrup))|khajur"),
    ("tamarind", r"tamarind|imli"),
    ("fruit concentrate", r"(?:apple|orange|mango|grape|pineapple|guava|litchi|lychee|plum|pear|pomegranate|mixed\s*fruit|fruit|berry|cranberry|strawberry)?\s*(?:fruit\s*)?(?:juice\s*)?concentrates?"),
    ("dried fruit", r"(?:dried|dehydrated|candied)\s*(?:fruits?|cranberr(?:y|ies)|apricots?|figs?|apples?|blueberr(?:y|ies)|strawberr(?:y|ies))|anjeer|cranberr(?:y|ies)|figs?|tutti\s*frutti"),
    ("dry mango powder", r"(?:dry|dried)\s*mango|amchu?r"),
    ("lemon", r"(?:lemon|lime)(?:\s*juice)?"),
    ("fruit juice", r"(?:apple|orange|mango|grape|pineapple|guava|litchi|lychee|pomegranate|mixed\s*fruit|fruit)\s*juices?"),
    ("fruit", r"(?:apple|orange|mango|alphonso|totapuri|pineapple|guava|litchi|lychee|pomegranate|mixed\s*fruit|fruit|banana|papaya|strawberry|blueberry|raspberry|jamun)(?:\s*(?:pulp|puree|pieces|chunks))?"),
    ("tomato", r"tomato(?:es)?(?:\s*(?:paste|puree|concentrate))?"),
    ("onion", r"onions?"),
    ("garlic", r"garlic"),
    ("ginger", r"ginger"),
    ("vegetables", r"(?:mixed\s*)?vegetables?|carrots?|spinach|beetroot|beans|cabbage|capsicum|mushrooms?|mint\s*leaves|green\s*chill?i(?:es)?|pumpkin"),
    ("sesame", r"sesame(?:\s*seeds?)?|\btil\b|gingelly"),
    ("mustard seed", r"mustard(?:\s*seeds?)?"),
    ("seeds", r"(?:sunflower|pumpkin|flax|chia|melon|watermelon)\s*seeds?|flaxseeds?|alsi|magaz"),
    ("spices", r"(?:(?:mixed|ground)\s*)?spices?(?:\s*(?:and|&)?\s*condiments?)?|condiments?|masala|(?:red\s*)?chill?i(?:es)?|cumin|coriander|turmeric|haldi|(?:black|white|long)?\s*pepper|cardamom|cinnamon|cloves?|nutmeg|mace"
     r"|fennel|fenugreek|ajwain|carom|aniseed|star\s*anise|bay\s*lea(?:f|ves)|cassia|caraway|saffron|paprika|curry|nigella|kalonji|dill"),
    ("herbs", r"herbs?|oregano|basil|parsley|kasuri\s*methi|rosemary|thyme|curry\s*leaves|mint"),
    ("asafoetida", r"(?:compounded\s*)?asafo?etida|hing"),
    ("egg", r"eggs?(?:\s*(?:white|yolk))?|albumen"),
    ("soy sauce", r"soy\s*sauce"),
    ("vinegar", r"(?:synthetic\s*)?vinegar"),
    ("yeast extract", r"yeast\s*extracts?"),
    ("yeast", r"yeast"),
    ("monosodium glutamate", r"monosodium\s*glutamate|\bmsg\b"),
    ("coffee", r"coffee|chicory"),
    ("tea", r"\btea\b"),
    ("water", r"(?:carbonated|purified|treated|ro|drinking|potable|demineralised)?\s*water|\baqua\b"),
)  # fmt: skip
_PATTERNS = tuple((name, re.compile(pattern, re.I)) for name, pattern in _CLASSES)
_MIXED = {  # classes that are a blend of rows of the table
    "milk solids": ("milk powder", "whey powder"),
    "chocolate": ("dark chocolate", "milk chocolate"),
    "dry mango powder": ("dried fruit", "vegetables"),
}
_SMALL = re.compile(
    r"\b(?:e|ins)[\s-]*\d{3}|emuls|stabili[sz]er|preservative|acidity|regulator|antioxid|anti[\s-]*oxid|anti[\s-]*cak|colou?r|flavou?r(?!ed)"
    r"|raising|leavening|thick[ei]n|sweetener|humectant|vitamin|minerals?\b|improver|enhancer|sequest|gelling|conditioner|treatment\s*agent"
    r"|enzyme|lecithin|citric|\bacids?\b|\bgums?\b|\bagents?\b|bicarbonate|carbonate|phosphate|citrate|benzoate|sorbate|culture|baking\s*(?:powder|soda)|taurine|potassium\s*chloride|calcium|ferrous|sucralose|stevi|carotene|extract",
    re.I,
)
_ROUNDING = {"sodium_mg": 60.0, "fibre_g": 3.0, "sugars_g": 2.0, "added_sugars_g": 2.0}
SMALL_MOST = 5.0  # an additive or flavouring is never assumed to be more than 5% of a food
# Words that say how a food was treated, not what it is.
_PLAIN = re.compile(
    r"\b(?:and|or|with|of|from|the|in|edible|refined|powder(?:ed)?|flour|flakes?|grits?|meal|roasted|toasted|whole|grains?|dried|dry|dehydrated|fresh|raw"
    r"|puffed|parboiled|split|crushed|pieces?|paste|puree|pulp|seeds?|seed|nuts?|cereals?|products?|solids?|granules|natural|pure|organic|extruded|bits|kernels?"
    r"|green|red|black|white|yellow|kashmiri|rolled|instant|fried|salted|blanched|sliced|chopped|leaves|leaf|bulb|modified|non|gmo|cooked|mixed|ground|fine|coarse"
    r"|ingredients?|multi|contains?|bran|chips?|unpolished|polished|basmati|sprouted|medium|fat|low|high|added|used|premium|indian|degermed|sweetened|unsweetened|desiccated|desi|brown|broken|texturi[sz]?ed|protein|cane|fermented|malted|bleached|enriched|fortified|virgin|cold|pressed|double|dal|dhal|crispy|crisps|balls?|mix|mixture|blend)\b",
    re.I,
)

Range = np.ndarray  # shape (2, len(NUTRIENTS) + 1): lowest and highest content per 100 g


@dataclass(frozen=True)
class Amount:
    name: str
    low: float
    high: float
    printed: bool = False


@lru_cache(maxsize=1)
def _table() -> dict[str, Range]:
    table: dict[str, Range] = {}
    path = Path(__file__).parent / "data/composition.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            name = row["ingredient"]
            columns = [n for n in NUTRIENTS if n != "added_sugars_g"]
            ends = [[float(row[f"{n}_{end}"]) for n in columns] for end in ("low", "high")]
            low, high = ends
            # Some labels count fibre as carbohydrate and some do not.
            high[3] = min(100.0, high[3] + high[5])
            sugars = low[4], high[4]
            if name in {"malt extract", "fruit concentrate", _CONDENSED, "dark chocolate", "milk chocolate"}:
                added = (0.0, sugars[1])  # it depends on the maker what counts as added here
            else:
                added = sugars if name in SUGARS else (0.0, 0.0)
            water = float(row["water_g_low"]), float(row["water_g_high"])
            table[name] = np.array([[*low, added[0], water[0]], [*high, added[1], water[1]]])
    for name, parts in _MIXED.items():
        table[name] = _hull([table[part] for part in parts])
    return table


def _hull(ranges: list[Range]) -> Range:
    return np.array([np.min([r[0] for r in ranges], axis=0), np.max([r[1] for r in ranges], axis=0)])


ANYTHING: Range = np.array(
    [[0.0] * (WATER + 1), [100.0 if n != "sodium_mg" else 40_000.0 for n in NUTRIENTS] + [100.0]]
)

# Additives are not sugar, though a flavouring can be carried on some.
ADDITIVE: Range = ANYTHING.copy()
ADDITIVE[1, [NUTRIENTS.index("sugars_g"), NUTRIENTS.index("added_sugars_g")]] = 20.0


def classes(name: str) -> tuple[str, ...] | None:
    """The foods that a name on a pack stands for, or None when any part of it is not recognised."""
    rest, found = name, []
    for food, pattern in _PATTERNS:
        rest, count = pattern.subn(" ", rest)
        if count:
            found.append(food)
    if not found or re.search(r"[a-z]{3}", _PLAIN.sub(" ", rest), re.I):
        return None
    return tuple(found)


def is_small(item: Ingredient) -> bool:
    return bool(_SMALL.search(item.name)) and classes(item.name) is None


def composition(item: Ingredient) -> Range:
    """What 100 g of this ingredient can contain."""
    known = classes(item.name)
    if known:
        return _hull([_table()[food] for food in known])
    if is_small(item):
        return ADDITIVE
    if item.parts:
        return _hull([composition(part) for part in item.parts])
    return ANYTHING


def is_sugar(item: Ingredient) -> bool:
    known = classes(item.name)
    return known is not None and set(known) <= SUGARS


class Recipe:
    """Every recipe that fits the pack. Variables: one share per ingredient, then the yield.

    The yield is the weight of the finished food divided by the weight of what went in.
    """

    def __init__(
        self,
        items: list[Ingredient],
        nutrition: Mapping[str, float] | None = None,
        *,
        tolerance: float = 0.2,  # nutrition tables may be off by this share of the printed value
        slack: float = 1.0,  # and by rounding
        disorder: float = 0.5,  # small ingredients are not always in the right order
    ) -> None:
        self.items = items
        self.size = len(items)
        self._rows: list[np.ndarray] = []
        self._limits: list[float] = []
        self._ranges = np.array([composition(item) for item in items]).reshape(self.size, 2, WATER + 1)
        self._bounds: list[tuple[float, float]] = []
        for position, item in enumerate(items):
            high = SMALL_MOST if position and is_small(item) and item.percent is None else 100.0
            self._bounds.append((0.0, high))
        self._order(disorder)
        self._printed()
        self._water()
        if nutrition:
            self._nutrition(nutrition, tolerance, slack)
        self.fits = self._solve(np.zeros(self.size + 1)) is not None

    def _add(self, shares: np.ndarray, yield_: float, limit: float) -> None:
        """shares . x + yield_ * y <= limit"""
        self._rows.append(np.append(shares, yield_))
        self._limits.append(limit)

    def _unit(self, position: int) -> np.ndarray:
        row = np.zeros(self.size)
        row[position] = 1.0
        return row

    def _order(self, disorder: float) -> None:
        for i in range(self.size - 1):
            self._add(self._unit(i + 1) - self._unit(i), 0.0, disorder)

    def _printed(self) -> None:
        for i, item in enumerate(self.items):
            if item.percent is None:
                continue
            spare = 0.5 * 10.0**-item.decimals
            self._add(self._unit(i), 0.0, item.percent + spare)
            # A percentage may be of the finished food, which weighs less than what went into it.
            self._add(-self._unit(i), item.percent - spare, 0.0)

    def _water(self) -> None:
        self._add(-self._ranges[:, 1, WATER] / 100, -1.0, -1.0)

    def _nutrition(self, nutrition: Mapping[str, float], tolerance: float, slack: float) -> None:
        salted = any("salt" in (classes(item.name) or ()) for item in self.items)
        for column, nutrient in enumerate(NUTRIENTS):
            value = nutrition.get(nutrient)
            if value is None or (value == 0 and (nutrient == "fibre_g" or (nutrient == "sodium_mg" and salted))):
                continue  # packs print 0 g fibre when nobody measured it
            if nutrient == "sodium_mg" and value > 20_000:
                continue
            scale = 100.0 if nutrient == "sodium_mg" else 1.0
            spare = tolerance * value + slack * _ROUNDING.get(nutrient, 1.0)
            low, high = self._ranges[:, 0, column] / 100, self._ranges[:, 1, column] / 100
            self._add(low / scale, -(value + spare) / scale, 0.0)
            self._add(-high / scale, max(0.0, value - spare) / scale, 0.0)

    def _solve(self, objective: np.ndarray) -> float | None:
        result = linprog(
            objective,
            A_ub=np.array(self._rows),
            b_ub=np.array(self._limits),
            A_eq=[[1.0] * self.size + [0.0]],
            b_eq=[100.0],
            bounds=[*self._bounds, (0.2, 1.0)],
            method="highs",
        )
        return float(result.fun) if result.status == 0 else None

    def extremes(self, weights: Iterable[float]) -> tuple[float, float]:
        """The lowest and highest value of a weighted sum of the shares."""
        objective = np.append(np.fromiter(weights, float), 0.0)
        low, high = self._solve(objective), self._solve(-objective)
        assert low is not None and high is not None
        return low, -high

    def together(self, positions: Iterable[int]) -> tuple[float, float]:
        """The range for a group of ingredients, as a percentage of everything that went in."""
        chosen = set(positions)
        low, high = self.extremes(1.0 if i in chosen else 0.0 for i in range(self.size))
        return max(0.0, low), min(100.0, high)

    def amounts(self) -> list[Amount]:
        return [
            Amount(item.name, *self.together([i]), printed=item.percent is not None)
            for i, item in enumerate(self.items)
        ]


def fit(items: list[Ingredient], nutrition: Mapping[str, float] | None) -> tuple[Recipe, bool] | None:
    """The recipes that fit the pack, and whether the nutrition table could be used.

    Returns None when not even the printed percentages agree with the order of the list.
    """
    if not items:
        return None
    if nutrition:
        recipe = Recipe(items, nutrition)
        if recipe.fits:
            return recipe, True
    recipe = Recipe(items)
    return (recipe, False) if recipe.fits else None
