"""Parsing, consistency search and the two-pass reader, on hand-made OCR output."""

import io

import numpy as np
import pytest
from conftest import LABEL, PANEL, FakeOcr, table
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from foodlabel.imaging import load
from foodlabel.ocr import Line
from foodlabel.parse import Candidate, Reading
from foodlabel.reader import interpret, read_label
from foodlabel.reconcile import NUTRIENTS, atwater, check, reconcile


def test_reads_the_per_100_g_column() -> None:
    result = interpret(LABEL)
    assert result.panel.values == PANEL
    assert result.panel.review == set()
    assert result.panel.warnings == []


def test_column_order_does_not_matter() -> None:
    swapped = table(
        [
            ("Nutrition", "Per serve 30 g", "Per 100 g"),
            ("Energy (kcal)", "144", "480"),
            ("Protein (g)", "1.95", "6.5"),
            ("Carbohydrate (g)", "19.5", "65"),
            ("Total Fat (g)", "6.3", "21"),
            ("Sodium (mg)", "90", "300"),
        ]
    )
    values = interpret(swapped).panel.values
    assert values == {n: PANEL[n] for n in values}
    assert len(values) == 5


def test_daily_value_percentages_are_not_read_as_grams() -> None:
    lines = table(
        [
            ("Nutrition", "Per 100 g", "% RDA"),
            ("Energy (kcal)", "480", "24"),
            ("Protein (g)", "6.5", "12"),
            ("Carbohydrate (g)", "65", "22"),
            ("Total Fat (g)", "21", "31"),
        ]
    )
    assert interpret(lines).panel.values == {
        n: PANEL[n] for n in ("energy_kcal", "protein_g", "carbohydrate_g", "fat_g")
    }


@pytest.mark.parametrize("turns", [1, 3])
def test_sideways_photo(turns: int) -> None:
    sign = 1 if turns == 1 else -1
    sideways = [Line(l.text, sign * l.cy, -sign * l.cx, l.height, l.width, l.angle, l.score) for l in LABEL]
    assert interpret(sideways).panel.values == PANEL


def test_lost_decimal_point_is_repaired_from_the_energy_equation() -> None:
    lines = [Line("65" if l.text == "6.5" else l.text, l.cx, l.cy, l.width, l.height, l.angle, l.score) for l in LABEL]
    # The serving column (1.95 g in 30 g) and the energy equation both say 6.5.
    result = interpret(lines)
    assert result.panel.values["protein_g"] == pytest.approx(6.5)


def test_no_table() -> None:
    assert interpret(table([("Best before 12 months",), ("Net weight 200 g",)])).panel.values == {}
    assert interpret([]).panel.values == {}


def candidate(value: float, penalty: float) -> Candidate:
    return Candidate(value, penalty, "per_100", str(value), 0.99)


def reading(**candidates: list[Candidate]) -> Reading:
    result = Reading()
    result.candidates.update(candidates)
    return result


def test_search_prefers_values_that_fit_the_energy_equation() -> None:
    options = reading(
        energy_kcal=[candidate(400, 0.0)],
        fat_g=[candidate(100, 0.0), candidate(10, 0.8)],
        carbohydrate_g=[candidate(67.5, 0.0)],
        protein_g=[candidate(10, 0.0)],
    )
    assert reconcile(options).values["fat_g"] == 10
    assert reconcile(options, use_constraints=False).values["fat_g"] == 100


amount = st.floats(0, 100)


@given(
    st.dictionaries(st.sampled_from(NUTRIENTS), st.lists(st.tuples(amount, st.floats(0, 5)), min_size=1, max_size=4))
)
def test_search_only_returns_values_it_was_offered(offered: dict[str, list[tuple[float, float]]]) -> None:
    options = reading(**{n: [candidate(v, p) for v, p in c] for n, c in offered.items()})
    panel = reconcile(options)
    assert set(panel.values) == set(offered)
    assert all(panel.values[n] in [v for v, _ in offered[n]] for n in offered)


@given(st.floats(0, 33), st.floats(0, 33), st.floats(0, 33))
def test_a_consistent_panel_raises_no_warning(fat: float, carbohydrate: float, protein: float) -> None:
    values = {
        "fat_g": fat, "carbohydrate_g": carbohydrate, "protein_g": protein,
        "energy_kcal": atwater(fat, carbohydrate, protein),
        "saturated_fat_g": fat / 2, "sugars_g": carbohydrate / 2, "added_sugars_g": carbohydrate / 3,
    }  # fmt: skip
    assert check(values) == ([], set())


def test_check_names_the_suspects() -> None:
    warnings, suspects = check({"sugars_g": 40, "carbohydrate_g": 4})
    assert warnings == ["Sugars cannot be higher than carbohydrate. One of the two looks wrong."]
    assert suspects == {"sugars_g", "carbohydrate_g"}


def test_both_passes_agree_on_a_clean_label() -> None:
    result = read_label(np.zeros((1000, 1000, 3), np.uint8), FakeOcr(LABEL))
    assert result.zoomed
    assert result.panel.values == PANEL


def test_upload_keeps_the_detail_the_second_pass_needs() -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (4000, 3000)).save(buffer, "JPEG")
    assert load(buffer.getvalue()).shape == (3000, 4000, 3)


def test_unlabelled_columns_are_told_apart_by_their_ratio() -> None:
    """One column is a constant fraction of the other, and the serving size says which is which."""
    lines = table(
        [
            ("Nutrition facts, serving size 30 g", "", ""),
            ("Energy (kcal)", "144", "480"),
            ("Protein (g)", "1.95", "6.5"),
            ("Carbohydrate (g)", "19.5", "65"),
            ("Total Fat (g)", "6.3", "21"),
            ("Sodium (mg)", "90", "300"),
        ]
    )
    result = interpret(lines)
    assert result.panel.values == {n: PANEL[n] for n in result.panel.values}
    assert len(result.panel.values) == 5
    assert result.basis == "per_100"


def test_one_column_per_serving_is_converted() -> None:
    lines = table(
        [
            ("Nutrition, serving size 30 g", "Per serve"),
            ("Energy (kcal)", "144"),
            ("Protein (g)", "1.95"),
            ("Carbohydrate (g)", "19.5"),
            ("Total Fat (g)", "6.3"),
        ]
    )
    result = interpret(lines)
    assert result.panel.values["fat_g"] == pytest.approx(21)
    assert result.basis == "from_serving"


def test_a_column_without_a_heading_is_not_guessed() -> None:
    lines = table(
        [("Energy (kcal)", "144"), ("Protein (g)", "1.95"), ("Carbohydrate (g)", "19.5"), ("Total Fat (g)", "6.3")]
    )
    assert interpret(lines).basis == "unknown_basis"
