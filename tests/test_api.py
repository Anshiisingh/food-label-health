import io
import json
import struct
import threading
import zlib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
from conftest import LABEL, PANEL, FakeOcr
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from foodlabel import api
from foodlabel.config import Settings
from foodlabel.db import Product, Scan, load_catalogue
from foodlabel.ocr import Line

ME = {"age": 30, "sex": "female", "height_cm": 165, "weight_kg": 65, "conditions": ["diabetes"]}


def photo(size: tuple[int, int] = (800, 800), kind: str = "JPEG") -> dict[str, tuple[str, bytes]]:
    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, kind)
    return {"photo": ("label", buffer.getvalue())}


def ask(client: TestClient, **changes):
    return client.post("/api/advice", json={"values": PANEL, "portion_g": 30, "profile": ME} | changes)


def test_read_a_label(client: TestClient) -> None:
    body = client.post("/api/labels", files=photo()).json()
    assert body["values"] == PANEL
    assert body["review"] == []
    assert body["basis"] == "per_100"
    assert body["ultra_processed"] > 0.5


@pytest.mark.parametrize("data", [b"", b"not an image", photo()["photo"][1][:300]])
def test_unreadable_upload(client: TestClient, data: bytes) -> None:
    response = client.post("/api/labels", files={"photo": ("x.jpg", data)})
    assert response.status_code == 422
    assert response.json()["detail"] == "The file is not a readable photo. Use a JPEG, PNG or WebP file."


def test_photo_without_a_table(client: TestClient, ocr: FakeOcr) -> None:
    ocr.lines = []
    response = client.post("/api/labels", files=photo())
    assert response.status_code == 422
    assert "No nutrition table found" in response.json()["detail"]


def test_upload_limits(client: TestClient) -> None:
    assert client.post("/api/labels", files={"photo": ("x", bytes(12 * 1024 * 1024 + 1))}).status_code == 413
    assert client.post("/api/labels", files=photo((8000, 7000), "PNG")).status_code == 422


def test_advice_with_alternatives(client: TestClient) -> None:
    assert "Biscuits and cakes" in client.get("/api/categories").json()
    body = ask(client, category="Biscuits and cakes", portion_g=60).json()
    assert body["verdict"] == "limit"
    assert body["reasons"][0]["source_url"].startswith("https://")
    assert body["warnings"] == []
    brands = [a["brand"] for a in body["alternatives"]]
    assert brands and len(set(brands)) == len(brands)


@pytest.mark.parametrize(
    "changes",
    [
        {"values": {}},
        {"values": {"fat_g": 101}},
        {"values": {"fat_g": -1}},
        {"values": {"vitamin_c": 1}},
        {"portion_g": 0},
        {"profile": None},
        {"profile": ME | {"age": 12}},
        {"profile": ME | {"conditions": ["pregnancy"]}},
        {"profile_id": "both"},
    ],
)
def test_bad_advice_requests(client: TestClient, changes: dict) -> None:
    assert ask(client, **changes).status_code == 422


def test_profile_history_and_delete(client: TestClient, database_url: str) -> None:
    created = client.post("/api/profiles", json=ME).json()
    url = f"/api/profiles/{created['id']}"
    assert client.get(url).json() == created
    assert client.get(f"{url}/scans").json() == []

    salt_only = {"sodium_mg": 480}
    before = ask(client, values=salt_only, portion_g=100, profile=None, profile_id=created["id"], name="Papad ₹10")
    client.put(url, json=ME | {"conditions": ["hypertension"]})
    after = ask(client, values=salt_only, portion_g=100, profile=None, profile_id=created["id"], name="Papad ₹10")
    assert (before.json()["verdict"], after.json()["verdict"]) == ("sometimes", "limit")

    scans = client.get(f"{url}/scans").json()
    assert [s["verdict"] for s in scans] == ["limit", "sometimes"]  # newest first
    assert scans[0]["name"] == "Papad ₹10"
    assert scans[0]["values"] == salt_only

    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert ask(client, profile=None, profile_id=created["id"]).status_code == 404
    engine = create_engine(database_url)
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Scan)) == 0
    engine.dispose()


def test_advice_without_a_saved_profile_stores_nothing(client: TestClient, database_url: str) -> None:
    ask(client)
    engine = create_engine(database_url)
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Scan)) == 0
    engine.dispose()


def test_catalogue_loads_once(client: TestClient, database_url: str) -> None:
    engine = create_engine(database_url)
    count = load_catalogue(engine)
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Product)) == count > 2000
    engine.dispose()


def test_ingredients_from_a_photo(client: TestClient, ocr: FakeOcr) -> None:
    ocr.lines = [Line("Ingredients: sugar, milk solids, salt (INS 508)", 300, 100, 500, 24, 0.0, 0.99)]
    read = client.post("/api/ingredients", files=photo()).json()
    assert read["list_found"]
    request = {"text": read["text"], "allergies": ["milk"], "conditions": ["diabetes"]}
    body = client.post("/api/ingredients/check", json=request).json()
    assert (body["tone"], body["headline"]) == ("bad", "Do not eat this. It contains milk.")
    assert body["allergens"] == [
        {"allergen": "milk", "name": "milk", "presence": "contains", "seen_as": "milk", "yours": True}
    ]
    assert body["additives"] == [{"code": "508", "name": "potassium chloride"}]
    assert body["notes"][0]["source_url"].startswith("https://")

    ocr.lines = []
    assert client.post("/api/ingredients", files=photo()).status_code == 422
    assert client.post("/api/ingredients/check", json={"text": ""}).status_code == 422
    assert client.post("/api/ingredients/check", json={"text": "x", "allergies": ["dust"]}).status_code == 422


def test_allergies_are_saved_with_the_profile(client: TestClient) -> None:
    created = client.post("/api/profiles", json=ME | {"allergies": ["milk", "tree_nuts"]}).json()
    assert client.get(f"/api/profiles/{created['id']}").json()["allergies"] == ["milk", "tree_nuts"]
    assert ask(client, profile=None, profile_id=created["id"]).status_code == 200


def test_page_is_served(client: TestClient) -> None:
    assert "Is this food a good fit for you?" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/api/health").json() == {"status": "ok"}


def test_real_ocr_on_a_real_photo(database_url: str) -> None:
    """The sample photo, through the real OCR models and the HTTP API."""
    sample = Path(api.__file__).parent / "static/sample.jpg"
    with TestClient(api.create_app(Settings(database_url=database_url))) as client:
        body = client.post("/api/labels", files={"photo": sample.read_bytes()}).json()
    assert body["values"] == {
        "energy_kcal": 479, "fat_g": 24.8, "saturated_fat_g": 15.9, "trans_fat_g": 0.9, "carbohydrate_g": 59.3,
        "sugars_g": 29.1, "added_sugars_g": 27.5, "protein_g": 5.4, "sodium_mg": 250,
    }  # fmt: skip


def png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def test_hostile_images_are_refused_and_not_a_crash(client: TestClient) -> None:
    good = photo((64, 64), "PNG")["photo"][1]
    text_bomb = good[:33] + png_chunk(b"zTXt", b"a\0\0" + zlib.compress(b"a" * 100_000_000)) + good[33:]
    short_header = good[:8] + png_chunk(b"IHDR", b"\0\0") + good[33:]
    for data in (text_bomb, short_header, photo(kind="TIFF")["photo"][1], photo(kind="EPS")["photo"][1]):
        assert client.post("/api/labels", files={"photo": ("x.png", data)}).status_code == 422


@pytest.mark.parametrize("kind", ["PNG", "WEBP", "AVIF"])
def test_other_photo_formats(client: TestClient, kind: str) -> None:
    assert client.post("/api/labels", files=photo(kind=kind)).status_code == 200


def test_large_bodies_are_stopped_early(client: TestClient) -> None:
    big = 14 * 1024 * 1024
    assert client.post("/api/advice", content=bytes(big)).status_code == 413

    pieces_read = 0

    def pieces() -> Iterator[bytes]:  # no Content-Length
        nonlocal pieces_read
        for _ in range(100):
            pieces_read += 1
            yield bytes(1024 * 1024)

    sent = client.post("/api/labels", content=pieces(), headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert sent.status_code == 413


def test_only_so_many_photos_at_once(database_url: str) -> None:
    started, go_on = threading.Event(), threading.Event()

    class SlowOcr(FakeOcr):
        def read(self, image: np.ndarray) -> list[Line]:
            started.set()
            go_on.wait(10)
            return self.lines

    app = api.create_app(Settings(database_url=database_url, photos_at_once=1), SlowOcr(LABEL))
    with TestClient(app) as client, ThreadPoolExecutor(1) as pool:
        first = pool.submit(client.post, "/api/labels", files=photo())
        assert started.wait(10)
        assert client.post("/api/labels", files=photo()).status_code == 503
        go_on.set()
        assert first.result().status_code == 200
        assert client.post("/api/labels", files=photo()).status_code == 200


def test_security_headers(client: TestClient) -> None:
    for path in ("/", "/static/app.js", "/api/health", "/api/profiles/none"):
        headers = client.get(path).headers
        assert "frame-ancestors 'none'" in headers["content-security-policy"]
        assert headers["x-content-type-options"] == "nosniff"
    assert client.get("/api/health").headers["cache-control"] == "no-store"
    assert "content-security-policy" not in client.get("/docs").headers


def test_numbers_that_are_not_numbers(client: TestClient) -> None:
    for word in ("NaN", "Infinity", "-Infinity", "1e999"):
        body = json.dumps({"values": {"fat_g": 0}, "portion_g": 30, "profile": ME}).replace(
            '"fat_g": 0', f'"fat_g": {word}'
        )
        sent = client.post("/api/advice", content=body, headers={"Content-Type": "application/json"})
        assert sent.status_code == 422, word
