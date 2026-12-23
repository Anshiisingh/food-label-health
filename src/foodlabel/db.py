"""Tables and queries. MySQL in use; the tests also run on SQLite."""

from __future__ import annotations

import csv
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import JSON, DateTime, Float, ForeignKey, String, func, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .reconcile import NUTRIENTS

CATALOGUE = Path(__file__).parent / "data/catalogue.csv"


class Base(DeclarativeBase):
    pass


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)  # MySQL DATETIME has no zone


class Product(Base):
    """A product from the Open Food Facts catalogue, values per 100 g or ml."""

    __tablename__ = "products"

    code: Mapped[str] = mapped_column(String(13), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    brand: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(40), index=True)
    energy_kcal: Mapped[float] = mapped_column(Float)
    fat_g: Mapped[float] = mapped_column(Float)
    saturated_fat_g: Mapped[float] = mapped_column(Float)
    trans_fat_g: Mapped[float | None] = mapped_column(Float)
    carbohydrate_g: Mapped[float] = mapped_column(Float)
    sugars_g: Mapped[float] = mapped_column(Float)
    added_sugars_g: Mapped[float | None] = mapped_column(Float)
    fibre_g: Mapped[float | None] = mapped_column(Float)
    protein_g: Mapped[float] = mapped_column(Float)
    sodium_mg: Mapped[float] = mapped_column(Float)

    def panel(self) -> dict[str, float]:
        return {n: v for n in NUTRIENTS if (v := getattr(self, n)) is not None}


class ProfileRow(Base):
    """A saved profile. Its random id is the only key to it; there are no names or emails."""

    __tablename__ = "profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Scan(Base):
    """One judged food. Photos are never stored."""

    __tablename__ = "scans"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    portion_g: Mapped[float] = mapped_column(Float)
    values: Mapped[dict[str, float]] = mapped_column(JSON)
    verdict: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


def _catalogue_rows() -> Iterator[dict[str, Any]]:
    with open(CATALOGUE, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            yield {k: (float(v) if v else None) if k in NUTRIENTS else v for k, v in row.items()}


def load_catalogue(engine: Engine) -> int:
    """Fill the product table once. Returns how many products it holds."""
    with Session(engine) as session, session.begin():
        count = session.scalar(select(func.count()).select_from(Product)) or 0
        if count == 0:
            rows = list(_catalogue_rows())
            session.execute(insert(Product), rows)
            count = len(rows)
        return count
