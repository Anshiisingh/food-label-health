"""HTTP API and the web page."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from . import imaging, ingredients, tricks
from .advice import SOURCES, Advice, Condition, Goal, Profile, advise
from .amounts import fit
from .claims import RULES, Pack, check_claims
from .config import Settings
from .db import Product, ProfileRow, Scan, load_catalogue
from .ingredients import Allergen, Presence
from .ocr import Engine as OcrEngine
from .ocr import RapidEngine
from .processing import ultra_processed_probability
from .reader import read_front, read_ingredients, read_label
from .recipe import parse_ingredients
from .reconcile import check
from .web import Guard, invalid_input

STATIC = Path(__file__).parent / "static"

Grams = Annotated[float, Field(ge=0, le=100)]


class Nutrition(BaseModel):
    """Values per 100 g or 100 ml. Leave out what the label does not give."""

    model_config = ConfigDict(extra="forbid")

    energy_kcal: Annotated[float, Field(ge=0, le=910)] | None = None
    fat_g: Grams | None = None
    saturated_fat_g: Grams | None = None
    trans_fat_g: Grams | None = None
    carbohydrate_g: Grams | None = None
    sugars_g: Grams | None = None
    added_sugars_g: Grams | None = None
    fibre_g: Grams | None = None
    protein_g: Grams | None = None
    sodium_mg: Annotated[float, Field(ge=0, le=40_000)] | None = None

    def known(self) -> dict[str, float]:
        return self.model_dump(exclude_none=True)


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    age: int = Field(ge=18, le=100)
    sex: Literal["female", "male", "unspecified"] = "unspecified"
    height_cm: float = Field(ge=120, le=230)
    weight_kg: float = Field(ge=30, le=300)
    activity: Literal["low", "light", "moderate", "high"] = "light"
    conditions: list[Condition] = []
    goal: Goal = Goal.MAINTAIN
    allergies: list[Allergen] = []

    def to_profile(self) -> Profile:
        return Profile(**self.model_dump(exclude={"conditions", "allergies"}), conditions=frozenset(self.conditions))


class ProfileOut(ProfileIn):
    id: str


class LabelOut(BaseModel):
    values: dict[str, float]
    review: list[str]
    warnings: list[str]
    serving_size: float | None
    basis: str  # what the pack's numbers were per: "per_100", "from_serving" (converted here) or "unknown_basis"
    is_liquid: bool
    ultra_processed: float | None


class AdviceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    values: Nutrition
    portion_g: float = Field(gt=0, le=2000)
    is_liquid: bool = False
    category: str | None = Field(default=None, max_length=40)
    name: str = Field(default="", max_length=120)
    profile: ProfileIn | None = None
    profile_id: str | None = None

    @model_validator(mode="after")
    def one_profile(self) -> AdviceIn:
        if (self.profile is None) == (self.profile_id is None):
            raise ValueError("Send either profile or profile_id.")
        if not self.values.known():
            raise ValueError("Send at least one nutrition value.")
        return self


class ReasonOut(BaseModel):
    tone: str
    nutrient: str | None
    text: str
    source_name: str | None
    source_url: str | None


class IngredientsText(BaseModel):
    text: str
    list_found: bool


class IngredientsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=20_000)
    allergies: list[Allergen] = []
    conditions: list[Condition] = []
    goal: Goal = Goal.MAINTAIN


class AllergenOut(BaseModel):
    allergen: Allergen
    name: str
    presence: Presence
    seen_as: str
    yours: bool


class AdditiveOut(BaseModel):
    code: str
    name: str


class IngredientsOut(BaseModel):
    tone: Literal["bad", "caution", "unknown", "none"]
    headline: str
    caution: str
    list_found: bool
    allergens: list[AllergenOut]
    sugars: list[str]
    additives: list[AdditiveOut]
    notes: list[ReasonOut]


class FrontText(BaseModel):
    text: str


class PackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    front: str = Field(default="", max_length=5_000)
    ingredients: str = Field(default="", max_length=20_000)
    values: Nutrition = Nutrition()
    is_liquid: bool = False
    serving_size: float | None = Field(default=None, gt=0, le=2000)
    category: str | None = Field(default=None, max_length=40)


class ClaimOut(BaseModel):
    words: str
    status: Literal["conflict", "fine_print", "fits", "unclear"]
    text: str
    source_name: str | None
    source_url: str | None


class AmountOut(BaseModel):
    name: str
    low: float
    high: float
    printed: bool


class PackOut(BaseModel):
    claims: list[ClaimOut]
    tricks: list[ReasonOut]
    amounts: list[AmountOut]
    used_nutrition: bool  # False when the ranges come from the order of the list alone


class Alternative(BaseModel):
    code: str
    name: str
    brand: str
    verdict: str
    better: list[str]


class AdviceOut(BaseModel):
    verdict: str
    headline: str
    reasons: list[ReasonOut]
    levels: dict[str, str]
    shares: dict[str, float]
    max_portion_g: float | None
    needed: list[str]
    daily_energy_kcal: float
    daily_limits: dict[str, float]
    warnings: list[str]
    alternatives: list[Alternative]


class ScanOut(BaseModel):
    id: int
    name: str
    portion_g: float
    verdict: str
    values: dict[str, float]
    created_at: str


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session


Db = Annotated[Session, Depends(get_session)]


def _profile_row(session: Session, profile_id: str) -> ProfileRow:
    row = session.get(ProfileRow, profile_id)
    if row is None:
        raise HTTPException(404, "No such profile.")
    return row


COMPARED = {
    "sugars_g": "sugar", "saturated_fat_g": "saturated fat", "sodium_mg": "sodium",
    "energy_kcal": "energy",
}  # fmt: skip


def find_alternatives(
    session: Session,
    body: AdviceIn,
    profile: Profile,
    current: Advice,
    allergies: frozenset[Allergen] = frozenset(),
    limit: int = 3,
) -> list[Alternative]:
    """Products of the same kind with better numbers for this person, judged by the same rules.

    The catalogue has no ingredient lists. A name that gives away an allergen is left out, and the page
    says that the rest was not checked.
    """
    if not body.category:
        return []
    mine = body.values.known()
    if not all(n in mine for n in ("sugars_g", "saturated_fat_g", "sodium_mg")):
        return []  # a missing number would make this food look better than it is
    ranked = []
    for product in session.scalars(select(Product).where(Product.category == body.category)):
        panel = product.panel()
        result = advise(panel, profile, body.portion_g, body.is_liquid)
        if result.score >= 0.75 * current.score:
            continue
        better = [
            f"{1 - panel[n] / mine[n]:.0%} less {word}"
            for n, word in COMPARED.items()
            if mine.get(n) and panel[n] <= 0.75 * mine[n]
        ]
        worse = any(mine.get(n) is not None and panel[n] > 1.25 * mine[n] + 1 for n in COMPARED)
        if better and not worse:
            ranked.append((result.score, product, result, better))
    ranked.sort(key=lambda item: item[0])
    chosen: list[Alternative] = []
    for _, product, result, better in ranked:
        if product.name.lower() == body.name.strip().lower() or any(a.brand == product.brand for a in chosen):
            continue  # one per brand, so the list offers a real choice
        if allergies & {found.allergen for found in ingredients.analyse(f"Contains {product.name}").allergens}:
            continue
        chosen.append(
            Alternative(
                code=product.code, name=product.name, brand=product.brand, verdict=result.verdict, better=better
            )
        )
        if len(chosen) == limit:
            break
    return chosen


def create_app(settings: Settings | None = None, ocr: OcrEngine | None = None) -> FastAPI:
    """Build the app. Tests pass their own settings and a fake OCR engine."""
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = create_engine(settings.database_url, pool_pre_ping=True, pool_recycle=1800)
        load_catalogue(app.state.engine)
        app.state.ocr = ocr or RapidEngine(settings.ocr_threads)
        yield
        app.state.engine.dispose()

    app = FastAPI(title="Food label health", version="1.2.0", lifespan=lifespan)
    app.add_middleware(Guard, max_body=(settings.max_upload_mb + 1) * 1024 * 1024)
    app.add_exception_handler(RequestValidationError, invalid_input)
    slots = threading.BoundedSemaphore(settings.photos_at_once)
    decoding = threading.Lock()  # a large photo needs hundreds of MB while it is unpacked

    def photo_slot() -> Iterator[None]:
        if not slots.acquire(blocking=False):
            raise HTTPException(503, "The server is busy with other photos. Try again in a few seconds.")
        try:
            yield
        finally:
            slots.release()

    one_slot = [Depends(photo_slot)]

    @app.get("/api/health")
    def health(session: Db) -> dict[str, str]:
        session.execute(select(1))
        return {"status": "ok"}

    @app.get("/api/categories")
    def categories(session: Db) -> list[str]:
        return list(session.scalars(select(Product.category).distinct().order_by(Product.category)))

    def open_photo(photo: UploadFile) -> np.ndarray:
        limit = settings.max_upload_mb * 1024 * 1024
        data = photo.file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, f"The photo is larger than {settings.max_upload_mb} MB.")
        try:
            with decoding:
                return imaging.load(data)
        except imaging.BadImage as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/api/labels", dependencies=one_slot)
    def read_photo(photo: UploadFile, request: Request) -> LabelOut:
        """Read a nutrition label from a photo. The photo is processed in memory and not kept."""
        result = read_label(open_photo(photo), request.app.state.ocr)
        panel = result.panel
        if len(panel.values) < 2:
            raise HTTPException(422, "No nutrition table found. Fill the frame with the table and avoid glare.")
        return LabelOut(
            values=panel.values,
            review=sorted(panel.review),
            warnings=panel.warnings,
            serving_size=result.reading.serving_size,
            basis=result.basis,
            is_liquid=result.reading.is_liquid,
            ultra_processed=ultra_processed_probability(panel.values),
        )

    @app.post("/api/ingredients", dependencies=one_slot)
    def read_ingredient_photo(photo: UploadFile, request: Request) -> IngredientsText:
        """Read all text on a photo of an ingredient list, so that a person can correct it."""
        text = read_ingredients(open_photo(photo), request.app.state.ocr)[:20_000]
        if not text.strip():
            raise HTTPException(422, "No text found. Fill the frame with the ingredient list and avoid glare.")
        return IngredientsText(text=text, list_found=ingredients.analyse(text).list_found)

    @app.post("/api/ingredients/check")
    def check_ingredients(body: IngredientsIn) -> IngredientsOut:
        """Find allergens, sugars and additives. Nothing is stored. No answer means that a food is safe."""
        allergies = frozenset(body.allergies)
        report = ingredients.analyse(body.text, allergies, frozenset(body.conditions), body.goal)
        tone, headline = ingredients.verdict(report, allergies)
        return IngredientsOut(
            tone=tone,
            headline=headline,
            caution=ingredients.CAUTION,
            list_found=report.list_found,
            allergens=[
                AllergenOut(
                    allergen=f.allergen, name=ingredients.NAMES[f.allergen], presence=f.presence,
                    seen_as=f.seen_as, yours=f.allergen in allergies,
                )
                for f in report.allergens
            ],
            sugars=report.sugars,
            additives=[AdditiveOut(code=a.code, name=a.name) for a in report.additives],
            notes=[
                ReasonOut(
                    tone=n.tone, nutrient=None, text=n.text,
                    source_name=ingredients.SOURCES[n.source][0], source_url=ingredients.SOURCES[n.source][1],
                )
                for n in report.notes
            ],
        )  # fmt: skip

    @app.post("/api/front", dependencies=one_slot)
    def read_front_photo(photo: UploadFile, request: Request) -> FrontText:
        """Read the text on the front of a pack, so that its claims can be checked."""
        text = read_front(open_photo(photo), request.app.state.ocr)[:5_000]
        if not text.strip():
            raise HTTPException(422, "No text found. Fill the frame with the front of the pack.")
        return FrontText(text=text)

    @app.post("/api/pack")
    def check_pack(body: PackIn) -> PackOut:
        """Compare the front of a pack with its back. Nothing is stored."""
        listed = ingredients.ingredient_list(body.ingredients)
        items = parse_ingredients(listed)[:60] if listed.count(",") >= 1 else []
        values = body.values.known()
        found = fit(items, values)
        recipe, used = found if found else (None, False)
        pack = Pack.of(body.ingredients, items, values, body.is_liquid, body.serving_size, recipe, used or not found)
        remarks = [tricks.split_sugar(recipe), tricks.small_serving(body.serving_size, body.category)]
        amounts = recipe.amounts() if recipe and len(items) >= 2 else []
        return PackOut(
            claims=[
                ClaimOut(
                    words=c.words, status=c.status.value, text=c.text,
                    source_name=RULES[c.rule][0] if c.rule else None, source_url=RULES[c.rule][1] if c.rule else None,
                )
                for c in check_claims(body.front, pack)
            ],
            tricks=[
                ReasonOut(tone=t.tone, nutrient=None, text=t.text, source_name=t.source[0], source_url=t.source[1])
                for t in remarks
                if t
            ],
            amounts=[
                AmountOut(
                    name=a.name, printed=a.printed,
                    low=round(a.low if item.percent is None else item.percent, 1),
                    high=round(a.high if item.percent is None else item.percent, 1),
                )
                for a, item in zip(amounts, items, strict=False)
            ],
            used_nutrition=used,
        )  # fmt: skip

    @app.post("/api/profiles", status_code=201)
    def create_profile(body: ProfileIn, session: Db) -> ProfileOut:
        row = ProfileRow(data=body.model_dump(mode="json"))
        session.add(row)
        session.commit()
        return ProfileOut(id=row.id, **row.data)

    @app.get("/api/profiles/{profile_id}")
    def get_profile(profile_id: str, session: Db) -> ProfileOut:
        row = _profile_row(session, profile_id)
        return ProfileOut(id=row.id, **row.data)

    @app.put("/api/profiles/{profile_id}")
    def update_profile(profile_id: str, body: ProfileIn, session: Db) -> ProfileOut:
        row = _profile_row(session, profile_id)
        row.data = body.model_dump(mode="json")
        session.commit()
        return ProfileOut(id=row.id, **row.data)

    @app.delete("/api/profiles/{profile_id}", status_code=204)
    def delete_profile(profile_id: str, session: Db) -> Response:
        """Delete a profile and everything saved with it."""
        row = _profile_row(session, profile_id)
        session.execute(delete(Scan).where(Scan.profile_id == row.id))
        session.delete(row)
        session.commit()
        return Response(status_code=204)

    @app.get("/api/profiles/{profile_id}/scans")
    def list_scans(profile_id: str, session: Db) -> list[ScanOut]:
        _profile_row(session, profile_id)
        rows = session.scalars(select(Scan).where(Scan.profile_id == profile_id).order_by(Scan.id.desc()).limit(50))
        return [
            ScanOut(
                id=r.id, name=r.name, portion_g=r.portion_g, verdict=r.verdict, values=r.values,
                created_at=r.created_at.isoformat() + "Z",
            )
            for r in rows
        ]  # fmt: skip

    @app.post("/api/advice")
    def give_advice(body: AdviceIn, session: Db) -> AdviceOut:
        """Judge a food for one person. Saved to the history only when a profile_id is sent."""
        if body.profile_id is not None:
            stored: dict[str, Any] = _profile_row(session, body.profile_id).data
            chosen = ProfileIn(**stored)
        else:
            assert body.profile is not None
            chosen = body.profile
        profile = chosen.to_profile()
        values = body.values.known()
        result = advise(values, profile, body.portion_g, body.is_liquid, ultra_processed_probability(values))
        alternatives = find_alternatives(session, body, profile, result, frozenset(chosen.allergies))
        if body.profile_id is not None:
            session.add(
                Scan(
                    profile_id=body.profile_id, name=body.name, portion_g=body.portion_g,
                    values=values, verdict=result.verdict.value,
                )
            )  # fmt: skip
            session.commit()
        return AdviceOut(
            verdict=result.verdict,
            headline=result.headline,
            reasons=[
                ReasonOut(
                    tone=r.tone, nutrient=r.nutrient, text=r.text,
                    source_name=SOURCES[r.source][0] if r.source else None,
                    source_url=SOURCES[r.source][1] if r.source else None,
                )
                for r in result.reasons
            ],
            levels=result.levels,
            shares=result.shares,
            max_portion_g=result.max_portion_g,
            needed=result.needed,
            daily_energy_kcal=result.budget.energy_kcal,
            daily_limits={n: limit.amount for n, limit in result.budget.limits.items()},
            warnings=check(values)[0],
            alternatives=alternatives,
        )  # fmt: skip

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    return app
