"""Ingredient amounts, claims on the front and easy-to-miss tricks."""

import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

from foodlabel.amounts import NUTRIENTS, Recipe, classes, composition, fit
from foodlabel.claims import Pack, Status, check_claims
from foodlabel.layout import badges
from foodlabel.ocr import Line
from foodlabel.recipe import Ingredient, parse_ingredients
from foodlabel.tricks import small_serving, split_sugar

BISCUIT = "Refined Wheat Flour (Maida), Sugar, Palm Oil, Invert Syrup, Oats (4%), Honey, Salt"
BISCUIT_PANEL = {
    "energy_kcal": 480.0, "fat_g": 19.0, "carbohydrate_g": 70.0, "sugars_g": 26.0, "protein_g": 6.0, "sodium_mg": 350.0,
}  # fmt: skip


def pack(text: str = BISCUIT, adds_up: bool = True, **nutrition: float) -> Pack:
    items = parse_ingredients(text)
    found = fit(items, nutrition)
    return Pack.of(text, items, nutrition, recipe=found[0] if found else None, adds_up=adds_up)


def verdict(front: str, back: Pack) -> dict[str, Status]:
    return {claim.kind: claim.status for claim in check_claims(front, back)}


# --- the list ---------------------------------------------------------------------------------------


def test_parse_nested_list_and_percentages() -> None:
    items = parse_ingredients("Cereals (49.6%) [Wheat Flour (Atta) (19.1%), Rolled Oats (14.9%)], Sugar 12.5%, Salt")
    assert [(i.name, i.percent) for i in items] == [("Cereals", 49.6), ("Sugar", 12.5), ("Salt", None)]
    assert [part.percent for part in items[0].parts] == [19.1, 14.9]


@given(st.text(max_size=200))
def test_parse_never_fails(text: str) -> None:
    for item in parse_ingredients(text):
        assert item.percent is None or 0 <= item.percent <= 100


# --- amounts ----------------------------------------------------------------------------------------


def test_nutrition_narrows_the_range() -> None:
    items = parse_ingredients(BISCUIT)
    wide = Recipe(items).together([1])
    narrow = Recipe(items, BISCUIT_PANEL).together([1])
    assert narrow[1] - narrow[0] < wide[1] - wide[0]
    assert narrow[1] <= 35  # 26 g of sugar leaves little room for more


def test_nutrition_that_cannot_belong_is_not_used() -> None:
    found = fit(
        parse_ingredients("Sugar, Palm Oil, Cocoa Powder"), {"energy_kcal": 40.0, "fat_g": 1.0, "protein_g": 60.0}
    )
    assert found is not None and found[1] is False


FOODS = st.sampled_from(["sugar", "wheat flour", "palm oil", "milk powder", "salt"])


@given(st.lists(FOODS, min_size=2, max_size=5, unique=True), st.data())
def test_the_true_recipe_is_inside_the_range(names: list[str], data: st.DataObject) -> None:
    """Make a recipe, work out its nutrition from the table and check that the ranges hold it."""
    weights = sorted((data.draw(st.floats(1, 100)) for _ in names), reverse=True)
    shares = [100 * w / sum(weights) for w in weights]
    panel: dict[str, float] = {}
    ranges = [composition(Ingredient(name)) for name in names]
    for column, nutrient in enumerate(NUTRIENTS):
        middle = [(low[column] + high[column]) / 2 for low, high in ranges]
        panel[nutrient] = sum(share * value for share, value in zip(shares, middle, strict=True)) / 100
    found = fit([Ingredient(name) for name in names], panel)
    assert found is not None
    for share, amount in zip(shares, found[0].amounts(), strict=True):
        assert amount.low - 0.1 <= share <= amount.high + 0.1


def test_words_that_look_alike() -> None:
    assert classes("turmeric") == ("spices",)
    assert classes("pumpkin seeds") == ("seeds",)


# --- claims -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("front", "nutrition", "kind", "status"),
    [
        ("HIGH FIBRE", {"fibre_g": 6.0}, "high fibre", Status.FITS),
        ("High in Fiber", {"fibre_g": 3.0}, "high fibre", Status.CONFLICT),
        ("Source of fibre", {"fibre_g": 3.0}, "source of fibre", Status.FITS),
        ("HIGH PROTEIN", {}, "high protein", Status.UNCLEAR),
        ("Zero trans fat", {"trans_fat_g": 0.1}, "free from trans fat", Status.FITS),
        ("0% Trans-Fat", {"trans_fat_g": 0.2}, "free from trans fat", Status.CONFLICT),
        ("Low fat", {"fat_g": 3.1}, "low fat", Status.CONFLICT),
        ("LOW SODIUM", {"sodium_mg": 120.0}, "low sodium", Status.FITS),
    ],
)
def test_nutrient_claims(front: str, nutrition: dict[str, float], kind: str, status: Status) -> None:
    assert verdict(front, pack(**nutrition)) == {kind: status}


@pytest.mark.parametrize(
    ("front", "back", "expected"),
    [
        ("No added sugar", "Oats, Jaggery, Salt", {"no added sugar": Status.CONFLICT}),
        ("No refined sugar", "Oats, Jaggery, Salt", {"no added sugar": Status.FINE_PRINT}),
        ("No refined sugar", "Oats, Sugar, Salt", {"no added sugar": Status.CONFLICT}),
        ("No added sugar", "Oats, Almonds, Salt", {"no added sugar": Status.FITS}),
        ("NO MSG", "Rice, Yeast Extract, Salt", {"no added msg": Status.FINE_PRINT}),
        ("No preservatives", "Tomato, Salt, Preservative (211)", {"no preservatives": Status.CONFLICT}),
        ("0% Maida", "Wheat Flour (Atta), Oats, Salt", {"no maida": Status.FITS}),
        ("Zero maida", BISCUIT, {"no maida": Status.CONFLICT}),
        ("No palm oil", BISCUIT, {"no palm oil": Status.CONFLICT}),
        ("Made with oats", BISCUIT, {"oats": Status.FINE_PRINT}),
        ("100% natural", "Rice", {"natural": Status.FITS}),
        ("100% natural", BISCUIT, {"natural": Status.FINE_PRINT}),
        ("Real taste of home", BISCUIT, {}),
        ("Made with love. Milk biscuits", BISCUIT, {}),
    ],
)
def test_claims_about_ingredients(front: str, back: str, expected: dict[str, Status]) -> None:
    assert verdict(front, pack(back)) == expected


def test_one_no_for_a_list_of_things() -> None:
    found = verdict("NO ARTIFICIAL FLAVORS ARTIFICIAL COLORS PRESERVATIVES", pack("Potato, Palm Oil, Salt"))
    assert set(found) == {"no artificial flavours", "no artificial colours", "no preservatives"}


def test_gluten_free_is_never_confirmed() -> None:
    assert verdict("Gluten free", pack("Rice, Sugar, Salt")) == {"gluten free": Status.UNCLEAR}
    assert verdict("Gluten free", pack(BISCUIT)) == {"gluten free": Status.CONFLICT}


def test_no_accusation_from_words_of_two_claims() -> None:
    # "Protein" and "Rich in" belong to different badges here.
    found = verdict("Source Of Protein\nRich in Fibre", pack(protein_g=8.2, fibre_g=7.0))
    assert found == {"source of protein": Status.FITS, "high fibre": Status.FITS}
    assert verdict("SUPER LOW\nFAT CATS CLUB", pack(fat_g=20.0)) == {"low fat": Status.UNCLEAR}


def test_no_accusation_from_numbers_that_do_not_add_up() -> None:
    assert verdict("High fibre", pack(adds_up=False, fibre_g=2.0)) == {"high fibre": Status.UNCLEAR}


@given(st.text(max_size=200), st.text(max_size=100))
def test_any_text_is_accepted(front: str, back: str) -> None:
    check_claims(front, pack(back))


# --- tricks -----------------------------------------------------------------------------------------


def test_split_sugar() -> None:
    items = parse_ingredients("Wheat Flour (30%), Sugar (25%), Glucose Syrup (15%), Honey (10%), Palm Oil, Salt")
    trick = split_sugar(Recipe(items))
    assert trick is not None and trick.tone == "caution" and "3 names" in trick.text
    assert split_sugar(Recipe(parse_ingredients("Wheat Flour, Sugar, Palm Oil, Salt"))) is None
    assert split_sugar(None) is None


def test_small_serving() -> None:
    trick = small_serving(12.5, "Biscuits and cakes")
    assert trick is not None and "2.4 times" in trick.text
    assert small_serving(25, "Biscuits and cakes") is None
    assert small_serving(5, None) is None


# --- photos and the API -----------------------------------------------------------------------------


def line(text: str, x: float, y: float, height: float = 20) -> Line:
    return Line(text, x, y, 0.6 * height * len(text), height, 0.0, 0.99)


def test_badges_side_by_side_stay_apart() -> None:
    rows = badges([
        line("Rich in", 100, 100), line("Source of", 400, 100), line("Fibre", 100, 125), line("Protein", 400, 125),
    ]).split("\n")  # fmt: skip
    assert sorted(rows) == ["Rich in Fibre", "Source of Protein"]


def test_check_a_pack(client: TestClient) -> None:
    body = client.post(
        "/api/pack",
        json={
            "front": "Made with oats\nNo palm oil", "ingredients": BISCUIT, "values": BISCUIT_PANEL,
            "serving_size": 12.5, "category": "Biscuits and cakes",
        },
    ).json()  # fmt: skip
    assert {c["words"]: c["status"] for c in body["claims"]} == {
        "No palm oil": "conflict",
        "Made with oats": "fine_print",
    }
    assert body["used_nutrition"] is True
    assert any("one serving" in t["text"] for t in body["tricks"])
    oats = next(a for a in body["amounts"] if a["name"] == "Oats")
    assert (oats["low"], oats["high"], oats["printed"]) == (4, 4, True)
    assert client.post("/api/pack", json={}).json() == {
        "claims": [],
        "tricks": [],
        "amounts": [],
        "used_nutrition": False,
    }


def test_read_the_front(client: TestClient) -> None:
    from test_api import photo

    assert client.post("/api/front", files=photo()).json()["text"]
