"""Ingredient warnings. A missed allergen is the worst mistake here, so most tests are about those."""

import numpy as np
import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from foodlabel.advice import Condition, Goal
from foodlabel.ingredients import (
    Allergen,
    analyse,
    find_additives,
    find_allergens,
    find_sugars,
    ingredient_list,
    verdict,
)
from foodlabel.layout import reading_order
from foodlabel.ocr import Line
from foodlabel.reader import read_ingredients

BISCUIT = """INGREDIENTS: REFINED WHEAT FLOUR (MAIDA), SUGAR, PALM OIL, INVERT SYRUP,
RAISING AGENTS [INS 503(ii), INS 500(ii)], BUTTER, COLOURS (102, 15Od), EMULSIFIER (INS 322).
CONTAINS WHEAT, MILK. MAY CONTAIN NUT, SESAME & SULPHITE.
STORE IN A COOL PLACE"""


def found(text: str) -> dict[str, str]:
    return {f.allergen.value: f.presence.value for f in find_allergens(text)}


def test_a_whole_label() -> None:
    assert found(BISCUIT) == {
        "gluten": "contains", "milk": "contains", "tree_nuts": "may_contain", "sesame": "may_contain",
        "sulphites": "may_contain", "soy": "possible",
    }  # fmt: skip
    assert [a.code for a in find_additives(BISCUIT)] == ["503", "500", "102", "150d", "322"]
    assert find_sugars(ingredient_list(BISCUIT)) == ["sugar", "invert syrup"]
    assert analyse(BISCUIT).list_found


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Paneer, khoya, ghee", {"milk": "contains"}),
        ("Suji, atta", {"gluten": "contains"}),
        ("Badam and kaju", {"tree_nuts": "contains"}),
        ("Groundnut oil", {"peanut": "contains"}),
        ("White till, rai", {"sesame": "contains", "mustard": "contains"}),
        ("Preservative (INS 223)", {"sulphites": "contains"}),
        ("Hydrolysed vegetable protein", {"gluten": "possible", "soy": "possible"}),
        ("Made in a facility that also processes peanuts and milk", {"peanut": "may_contain", "milk": "may_contain"}),
        ("May contain traces of nuts. Contains milk", {"tree_nuts": "may_contain", "milk": "contains"}),
        # Misread by OCR
        ("Contains Mik, Sora and AImonds", {"milk": "contains", "soy": "contains", "tree_nuts": "contains"}),
        ("a plant that also processes sesame\nSEEDSANDMUSTARDS", {"sesame": "may_contain", "mustard": "may_contain"}),
        # Other foods with an allergen's name in them
        ("Coconut milk, cocoa butter, buckwheat, nutmeg, coconut, custard apple", {}),
        ("Almond milk", {"tree_nuts": "contains"}),
        ("Serve with 200 ml of cold milk", {}),
        ("Empty the sachet in 200m of cold milk", {}),
        ("Contains magnesium sulphate", {}),
        ("Eggless, dairy-free, no added nuts", {}),
        ("Gluten-free oats", {"gluten": "contains"}),
    ],
)
def test_allergen_wording(text: str, expected: dict[str, str]) -> None:
    assert found(text) == expected


@example("milk", "200 M", "")
@given(st.sampled_from(["milk", "peanut", "sesame", "wheat"]), st.text(max_size=60), st.text(max_size=60))
def test_a_plainly_printed_allergen_is_always_reported(word: str, before: str, after: str) -> None:
    allergen = {"wheat": "gluten"}.get(word, word)
    assert allergen in found(f"{before}\nContains: {word}\n{after}")


@given(st.text(max_size=300), st.sets(st.sampled_from(list(Allergen)), min_size=1))
def test_never_says_that_a_food_is_safe(text: str, allergies: set[Allergen]) -> None:
    tone, headline = verdict(analyse(text), frozenset(allergies))
    assert tone != "none"
    assert "safe" not in headline and "free" not in headline
    if tone == "unknown":
        assert "does not prove" in headline


def test_every_allergy_is_named_in_the_headline() -> None:
    report = analyse(BISCUIT)
    tone, headline = verdict(report, frozenset({Allergen.MILK, Allergen.TREE_NUTS, Allergen.EGG}))
    assert (tone, headline) == ("bad", "Do not eat this. It contains milk. It may also contain tree nuts.")
    assert verdict(report, frozenset({Allergen.SESAME}))[0] == "bad"
    assert verdict(report, frozenset({Allergen.SOY}))[0] == "caution"


def test_notes_follow_the_person() -> None:
    text = "Ingredients: Sugar, water, phosphoric acid (INS 338), sweetener (951), colour (INS 110), salt"
    plain = {n.source for n in analyse(text).notes}
    assert plain == {"sugar", "colours", "sweeteners"}
    kidney = analyse(text, conditions=frozenset({Condition.KIDNEY_DISEASE}))
    assert "phosphates" in {n.source for n in kidney.notes}
    diabetic = analyse(text, conditions=frozenset({Condition.DIABETES}))
    assert "sweeteners" not in {n.source for n in diabetic.notes}  # the WHO advice leaves them out
    assert next(n.tone for n in diabetic.notes if n.source == "sugar") == "bad"
    slimmer = analyse(text, goal=Goal.LOSE_WEIGHT)
    assert next(n.tone for n in slimmer.notes if n.source == "sweeteners") == "caution"


def test_amounts_are_not_additives() -> None:
    assert find_additives("Empty the sachet 30g in 200 ml of water. Serves 4 (150)") == []


def line(text: str, left: float, y: float, size: float = 20) -> Line:
    width = 10.0 * len(text)
    return Line(text, left + width / 2, y, width, size, 0.0, 0.99)


def test_columns_are_not_mixed() -> None:
    text = reading_order(
        [
            line("Ingredients: sugar, may", 0, 100), line("Energy 480 kcal", 400, 100),
            line("contain traces of milk", 0, 130), line("Protein 6 g", 400, 130),
        ]
    )  # fmt: skip
    assert "may\ncontain traces of milk" in text


class SkipsSmallPrint:
    """Finds the allergy line only when it is enlarged."""

    name = "fake"

    def read(self, image: np.ndarray) -> list[Line]:
        if image.shape[0] == 1000:
            return [line("Ingredients: rice, salt, oil", 50, 100)]
        return [line("Contains milk", 50, 200)]


def test_small_print_is_read_in_enlarged_parts() -> None:
    text = read_ingredients(np.zeros((1000, 1000, 3), np.uint8), SkipsSmallPrint())
    assert "rice, salt, oil" in text
    assert found(text) == {"milk": "contains"}
