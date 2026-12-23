import os
from collections.abc import Iterator

import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from foodlabel.api import create_app
from foodlabel.config import Settings
from foodlabel.db import Base
from foodlabel.ocr import Line


def table(rows: list[tuple[str, ...]], step: float = 40, first: float = 100) -> list[Line]:
    """OCR output for a plain table: one label column, then one column per value."""
    lines = []
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            if text:
                x = 150 if c == 0 else 250 + 200 * c
                lines.append(Line(text, x, first + r * step, 12.0 * len(text), 24, 0.0, 0.99))
    return lines


LABEL = table(
    [
        ("Nutritional Information", "Per 100 g", "Per serve 30 g"),
        ("Energy (kcal)", "480", "144"),
        ("Protein (g)", "6.5", "1.95"),
        ("Carbohydrate (g)", "65", "19.5"),
        ("Total Sugars (g)", "22", "6.6"),
        ("Added Sugars (g)", "20", "6"),
        ("Total Fat (g)", "21", "6.3"),
        ("Saturated Fat (g)", "10", "3"),
        ("Trans Fat (g)", "0", "0"),
        ("Sodium (mg)", "300", "90"),
    ]
)
PANEL = {
    "energy_kcal": 480, "protein_g": 6.5, "carbohydrate_g": 65, "sugars_g": 22, "added_sugars_g": 20,
    "fat_g": 21, "saturated_fat_g": 10, "trans_fat_g": 0, "sodium_mg": 300,
}  # fmt: skip


class FakeOcr:
    """Returns fixed lines whatever the photo, so API tests are fast and exact."""

    name = "fake"

    def __init__(self, lines: list[Line]) -> None:
        self.lines = lines

    def read(self, image: np.ndarray) -> list[Line]:
        return self.lines


@pytest.fixture
def database_url(tmp_path, monkeypatch) -> Iterator[str]:
    """A migrated, empty database: MySQL when FOODLABEL_TEST_DATABASE_URL is set, else SQLite."""
    url = os.environ.get("FOODLABEL_TEST_DATABASE_URL") or f"sqlite:///{tmp_path}/test.db"
    engine = create_engine(url)
    with engine.begin() as connection:
        Base.metadata.drop_all(connection)
        connection.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    monkeypatch.setenv("FOODLABEL_DATABASE_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    yield url
    engine.dispose()


@pytest.fixture
def ocr() -> FakeOcr:
    return FakeOcr(LABEL)


@pytest.fixture
def client(database_url: str, ocr: FakeOcr) -> Iterator[TestClient]:
    with TestClient(create_app(Settings(database_url=database_url), ocr)) as client:
        yield client
