"""Choose one value per nutrient so that the whole panel is physically consistent.

OCR mistakes are rarely visible in one number ("119" for "11.9" looks fine) but they break the
arithmetic of the panel. Four facts hold for almost every food:

* energy is close to 4 x protein + 4 x carbohydrate + 9 x fat (Atwater factors, kcal per gram);
* protein + carbohydrate + fat + fibre cannot exceed 100 g in 100 g;
* saturated and trans fat are parts of fat; sugars are part of carbohydrate;
* added sugars are part of sugars.

The parser proposes readings with penalties. This module picks the combination with the lowest
total of penalties and violations, by exhaustive search over the four numbers that share the energy
equation and then one by one for the rest.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from .parse import Candidate, Reading

MACROS = ("fat_g", "carbohydrate_g", "protein_g")
NUTRIENTS = (
    "energy_kcal", "fat_g", "saturated_fat_g", "trans_fat_g", "carbohydrate_g",
    "sugars_g", "added_sugars_g", "fibre_g", "protein_g", "sodium_mg",
)  # fmt: skip
UPPER = {"energy_kcal": 910.0, "sodium_mg": 40_000.0}
PART_OF = {
    "saturated_fat_g": "fat_g",
    "trans_fat_g": "fat_g",
    "sugars_g": "carbohydrate_g",
    "added_sugars_g": "sugars_g",
}
PER_NUTRIENT = 7  # candidates kept per nutrient in the joint search
MISMATCH_CAP = 4.0  # labels themselves are sometimes inconsistent; never outweigh clear print


@dataclass
class Panel:
    """The chosen values per 100 g or 100 ml, and what a person should double-check."""

    values: dict[str, float] = field(default_factory=dict)
    chosen: dict[str, Candidate] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    review: set[str] = field(default_factory=set)


def atwater(fat: float, carbohydrate: float, protein: float) -> float:
    return 9 * fat + 4 * carbohydrate + 4 * protein


def energy_mismatch(energy: float, expected: float) -> float:
    """0 when energy fits the macronutrients, 1 at a 12% (or 12 kcal) gap, growing quadratically."""
    return ((energy - expected) / max(12.0, 0.12 * max(energy, expected))) ** 2


def _shortlist(reading: Reading, nutrient: str) -> list[Candidate]:
    unique: dict[float, Candidate] = {}
    limit = UPPER.get(nutrient, 100.5)
    for candidate in reading.candidates.get(nutrient, []):
        if candidate.value > limit:
            continue
        known = unique.get(candidate.value)
        if known is None or candidate.penalty < known.penalty:
            unique[candidate.value] = candidate
    return sorted(unique.values(), key=lambda c: c.penalty)[:PER_NUTRIENT]


def _basis_cost(group: tuple[Candidate | None, ...]) -> float:
    """Values of one panel should share one basis (all per 100 g, or all scaled from a serving)."""
    return 0.7 * (len({c.source for c in group if c is not None}) - 1)


def reconcile(reading: Reading, use_constraints: bool = True) -> Panel:
    """Pick the best value for every nutrient that has at least one reading."""
    options = {n: _shortlist(reading, n) for n in NUTRIENTS}
    panel = Panel()
    if not use_constraints:
        for nutrient, candidates in options.items():
            plain = [c for c in candidates if c.repair is None]
            if plain:
                panel.chosen[nutrient] = plain[0]
        panel.values = {n: c.value for n, c in panel.chosen.items()}
        return panel

    pools: list[list[Candidate | None]] = [list(options[n]) or [None] for n in ("energy_kcal", *MACROS)]
    best, best_cost = None, float("inf")
    for group in itertools.product(*pools):
        cost = sum(c.penalty for c in group if c is not None) + _basis_cost(group)
        energy, *macros = group
        amounts = [m.value if m is not None else 0.0 for m in macros]
        if sum(amounts) > 101:
            cost += 5
        if energy is not None and all(m is not None for m in macros):
            cost += min(MISMATCH_CAP, energy_mismatch(energy.value, atwater(*amounts)))
        if cost < best_cost:
            best, best_cost = group, cost
    assert best is not None
    for nutrient, candidate in zip(("energy_kcal", *MACROS), best, strict=True):
        if candidate is not None:
            panel.chosen[nutrient] = candidate

    main_source = _most_common([c.source for c in panel.chosen.values()])
    for nutrient in ("saturated_fat_g", "trans_fat_g", "sugars_g", "added_sugars_g", "fibre_g", "sodium_mg"):
        if not options[nutrient]:
            continue
        whole = panel.chosen.get(PART_OF.get(nutrient, ""))

        def cost_of(c: Candidate, whole: Candidate | None = whole) -> float:
            too_big = whole is not None and c.value > whole.value * 1.02 + 0.15
            return c.penalty + (2.6 if too_big else 0) + (0.7 if c.source != main_source else 0)

        panel.chosen[nutrient] = min(options[nutrient], key=cost_of)

    panel.values = {n: c.value for n, c in panel.chosen.items()}
    explain(panel)
    return panel


def _most_common(items: list[str]) -> str:
    return max(dict.fromkeys(items), key=items.count) if items else ""  # the first one wins a tie


def check(values: dict[str, float]) -> tuple[list[str], set[str]]:
    """Describe, in plain words, every way the panel does not add up."""
    warnings: list[str] = []
    suspects: set[str] = set()
    if all(n in values for n in ("energy_kcal", *MACROS)):
        expected = atwater(*(values[n] for n in MACROS))
        if energy_mismatch(values["energy_kcal"], expected) > 2.25:
            warnings.append(
                f"Energy reads {values['energy_kcal']:.0f} kcal, but the fat, carbohydrate and protein "
                f"add up to about {expected:.0f} kcal. One of these four may be misread."
            )
            suspects.update(("energy_kcal", *MACROS))
    if sum(values.get(n, 0) for n in MACROS) > 101:
        warnings.append("Fat, carbohydrate and protein add up to more than 100 g in 100 g.")
        suspects.update(MACROS)
    for part, whole in PART_OF.items():
        if part in values and whole in values and values[part] > values[whole] * 1.02 + 0.15:
            warnings.append(
                f"{pretty(part)} cannot be higher than {pretty(whole).lower()}. One of the two looks wrong."
            )
            suspects.update((part, whole))
    return warnings, suspects


def pretty(nutrient: str) -> str:
    names = {"energy_kcal": "Energy", "fibre_g": "Fibre", "trans_fat_g": "Trans fat"}
    return names.get(nutrient, nutrient.rsplit("_", 1)[0].replace("_", " ").capitalize())


def explain(panel: Panel) -> None:
    """Fill in the warnings and the set of values a person should double-check."""
    panel.warnings, panel.review = check(panel.values)
    for nutrient, candidate in panel.chosen.items():
        if candidate.repair or candidate.source == "unknown_basis" or candidate.score < 0.8:
            panel.review.add(nutrient)
    missing = [pretty(n).lower() for n in ("energy_kcal", *MACROS, "sodium_mg") if n not in panel.values]
    if missing:
        panel.warnings.append("Could not read: " + ", ".join(missing) + ".")
