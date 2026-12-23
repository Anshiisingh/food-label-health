"""OCR engines behind one small interface: image in, positioned lines of text out."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from functools import partial
from itertools import pairwise
from typing import Any, Protocol

import numpy as np


@dataclass(frozen=True)
class Line:
    """A piece of text with its centre, size and tilt (radians, clockwise positive)."""

    text: str
    cx: float
    cy: float
    width: float
    height: float
    angle: float
    score: float

    def moved(self, dx: float, dy: float, scale: float) -> Line:
        """Undo a crop-and-enlarge: scale down, then shift."""
        return Line(
            self.text, self.cx / scale + dx, self.cy / scale + dy,
            self.width / scale, self.height / scale, self.angle, self.score,
        )  # fmt: skip


class Engine(Protocol):
    name: str

    def read(self, image: np.ndarray) -> list[Line]: ...


def from_quad(quad: np.ndarray, text: str, score: float) -> Line:
    """Build a Line from four corners ordered clockwise from top-left."""
    centre = quad.mean(axis=0)
    along = (quad[1] - quad[0] + quad[2] - quad[3]) / 2
    down = (quad[3] - quad[0] + quad[2] - quad[1]) / 2
    return Line(
        text, float(centre[0]), float(centre[1]),
        float(np.hypot(*along)), float(np.hypot(*down)),
        math.atan2(float(along[1]), float(along[0])), score,
    )  # fmt: skip


class RapidEngine:
    """PP-OCR text detection and recognition models on ONNX Runtime (CPU)."""

    name = "rapidocr"

    def __init__(self, threads: int = 4) -> None:
        from rapidocr import RapidOCR

        self._ocr = RapidOCR(
            params={
                "Global.log_level": "error",
                "EngineConfig.onnxruntime.intra_op_num_threads": threads,
            }
        )
        self._lock = threading.Lock()  # the pipeline object keeps per-call state

    def read(self, image: np.ndarray) -> list[Line]:
        with self._lock:
            result: Any = self._ocr(image)
        if result.boxes is None:
            return []
        return [
            from_quad(np.asarray(quad, dtype=float), text, float(score))
            for quad, text, score in zip(result.boxes, result.txts, result.scores, strict=True)
        ]


class TesseractEngine:
    """Tesseract, kept as the baseline the evaluation compares against."""

    name = "tesseract"

    def read(self, image: np.ndarray) -> list[Line]:
        import cv2
        import pytesseract

        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        read = partial(pytesseract.image_to_data, rgb, output_type=pytesseract.Output.DICT)
        try:
            data = read(timeout=15)
        except RuntimeError:
            # Page layout analysis can take minutes on a busy photo; sparse-text mode does not.
            data = read(config="--psm 11")
        rows: dict[tuple[int, int, int], list[int]] = {}
        for i, text in enumerate(data["text"]):
            if text.strip() and float(data["conf"][i]) > 0:
                key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
                rows.setdefault(key, []).append(i)
        lines = []
        for words in rows.values():
            # Tesseract runs table columns together; split a line where the gap is wide.
            group = [words[0]]
            for previous, i in pairwise(words):
                gap = data["left"][i] - data["left"][previous] - data["width"][previous]
                if gap > 1.5 * data["height"][i]:
                    lines.append(self._join(data, group))
                    group = []
                group.append(i)
            lines.append(self._join(data, group))
        return lines

    @staticmethod
    def _join(data: dict[str, Any], words: list[int]) -> Line:
        left = min(data["left"][i] for i in words)
        top = min(data["top"][i] for i in words)
        right = max(data["left"][i] + data["width"][i] for i in words)
        bottom = max(data["top"][i] + data["height"][i] for i in words)
        score = sum(float(data["conf"][i]) for i in words) / len(words) / 100
        text = " ".join(data["text"][i] for i in words)
        return Line(text, (left + right) / 2, (top + bottom) / 2, right - left, bottom - top, 0.0, score)
