import pytest
from conftest import PANEL
from hypothesis import given
from hypothesis import strategies as st

from foodlabel.advice import (
    SOURCES,
    Condition,
    Goal,
    Profile,
    Verdict,
    advise,
    daily_budget,
    energy_need,
    traffic_light,
)
from foodlabel.processing import ultra_processed_probability

ANYONE = Profile(age=30, sex="female", height_cm=165, weight_kg=65)


def person(*conditions: Condition, goal: Goal = Goal.MAINTAIN) -> Profile:
    return Profile(30, "female", 165, 65, conditions=frozenset(conditions), goal=goal)


def test_energy_matches_a_hand_calculation() -> None:
    # Mifflin-St Jeor: 10 x 65 + 6.25 x 165 - 5 x 30 - 161 = 1370.25; lightly active x 1.375
    assert energy_need(ANYONE) == pytest.approx(1370.25 * 1.375)


def test_conditions_change_the_limits() -> None:
    usual = daily_budget(ANYONE).limits
    assert usual["sodium_mg"].amount == 2000
    assert daily_budget(person(Condition.HYPERTENSION)).limits["sodium_mg"].amount == 1500
    assert daily_budget(person(Condition.DIABETES)).limits["sugars_g"].amount == pytest.approx(
        usual["sugars_g"].amount / 2, abs=0.1
    )
    assert daily_budget(person(Condition.HIGH_CHOLESTEROL)).limits["saturated_fat_g"].amount == pytest.approx(
        usual["saturated_fat_g"].amount * 0.6, abs=0.1
    )
    assert "protein_g" not in usual
    kidney = daily_budget(person(Condition.KIDNEY_DISEASE, goal=Goal.GAIN_MUSCLE))
    assert kidney.limits["protein_g"].amount == 52  # the kidney limit wins over the muscle target
    assert "protein_g" not in kidney.targets


def test_the_same_food_gets_different_advice() -> None:
    salty = {"energy_kcal": 100, "fat_g": 1, "saturated_fat_g": 0.2, "sugars_g": 1, "sodium_mg": 480}
    assert advise(salty, ANYONE, 100).verdict == Verdict.SOMETIMES
    assert advise(salty, person(Condition.HYPERTENSION), 100).verdict == Verdict.LIMIT


def test_plain_food_is_a_good_fit() -> None:
    lentils = {
        "energy_kcal": 116, "fat_g": 0.4, "saturated_fat_g": 0.1, "carbohydrate_g": 20, "sugars_g": 1.8,
        "added_sugars_g": 0, "fibre_g": 7.9, "protein_g": 9, "sodium_mg": 2,
    }  # fmt: skip
    result = advise(lentils, person(*Condition), 150)
    assert result.verdict in (Verdict.GOOD, Verdict.SOMETIMES)
    assert advise(lentils, ANYONE, 150).verdict == Verdict.GOOD


def test_missing_numbers_are_not_called_good() -> None:
    result = advise({"energy_kcal": 50}, ANYONE, 30)
    assert result.verdict == Verdict.UNKNOWN
    assert "sodium" in result.reasons[-1].text


def test_wording_names_the_right_nutrient() -> None:
    texts = " ".join(r.text for r in advise(PANEL, person(*Condition), 100).reasons)
    assert "g of added sugar in 100 g" in texts
    assert "added sodium" not in texts and "added saturated" not in texts


def test_a_vanishingly_small_amount_sets_no_portion_limit() -> None:
    assert advise({"sodium_mg": 5e-324}, ANYONE, 100).max_portion_g is None


def test_traffic_light_edges() -> None:
    assert [traffic_light("sugars_g", v, False) for v in (5.0, 5.1, 22.5, 22.6)] == ["low", "medium", "medium", "high"]
    assert traffic_light("sugars_g", 11.3, True) == "high"


panels = st.fixed_dictionaries(
    {"energy_kcal": st.floats(0, 900), "sodium_mg": st.floats(0, 5000)}
    | {n: st.floats(0, 100) for n in ("fat_g", "saturated_fat_g", "sugars_g", "protein_g")}
)
people = st.builds(
    Profile,
    age=st.integers(18, 100),
    sex=st.sampled_from(["female", "male", "unspecified"]),
    height_cm=st.floats(120, 230),
    weight_kg=st.floats(30, 300),
    activity=st.sampled_from(["low", "light", "moderate", "high"]),
    conditions=st.frozensets(st.sampled_from(Condition)),
    goal=st.sampled_from(Goal),
)


@given(panels, people, st.floats(1, 1000))
def test_every_claim_has_a_source_and_the_portion_is_safe(
    panel: dict[str, float], who: Profile, portion: float
) -> None:
    result = advise(panel, who, portion)
    assert all(r.source in SOURCES for r in result.reasons if r.tone in ("bad", "caution", "good"))
    if result.max_portion_g and result.max_portion_g > 1:
        smaller = advise(panel, who, result.max_portion_g)
        assert max(smaller.shares.values()) <= 0.2 + 1e-3


@given(panels, people, st.floats(1, 500))
def test_eating_more_never_improves_the_verdict(panel: dict[str, float], who: Profile, portion: float) -> None:
    order = [Verdict.UNKNOWN, Verdict.GOOD, Verdict.SOMETIMES, Verdict.LIMIT]
    assert order.index(advise(panel, who, portion).verdict) <= order.index(advise(panel, who, portion * 2).verdict)


def test_processing_model() -> None:
    biscuit = ultra_processed_probability(PANEL)
    lentils = ultra_processed_probability(
        {"energy_kcal": 350, "fat_g": 1, "saturated_fat_g": 0.2, "carbohydrate_g": 60, "sugars_g": 2, "fibre_g": 11,
         "protein_g": 25, "sodium_mg": 5}
    )  # fmt: skip
    assert biscuit is not None and lentils is not None
    assert biscuit > 0.8 > 0.3 > lentils
    assert ultra_processed_probability({"energy_kcal": 100}) is None


def test_what_would_make_it_okay_is_enough() -> None:
    panel = {"added_sugars_g": 40.0, "sodium_mg": 1500.0, "saturated_fat_g": 1.0}
    result = advise(panel, ANYONE, 50)
    assert [text.split(":")[0] for text in result.needed] == ["added sugar", "sodium"]
    assert all("at most" in text for text in result.needed)
    assert advise({"added_sugars_g": 2.0, "sodium_mg": 50.0}, ANYONE, 30).needed == []
