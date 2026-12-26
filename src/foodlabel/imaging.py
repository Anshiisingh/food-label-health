"""Image clean-up before and between OCR passes."""

from __future__ import annotations

import io

import cv2
import numpy as np
from PIL import Image, ImageOps

MAX_SIDE = 4000  # the second OCR pass crops from this, so keep the detail of a phone photo
MAX_PIXELS = 50_000_000
# What phones and browsers produce. Pillow knows dozens more, and each one is more code for a hostile file to reach.
FORMATS = ("JPEG", "PNG", "WEBP", "AVIF")


class BadImage(ValueError):
    """The upload is not an image we can read."""


def load(data: bytes) -> np.ndarray:
    """Decode an upload to an upright BGR array no larger than MAX_SIDE."""
    try:
        opened = Image.open(io.BytesIO(data), formats=FORMATS)
        if opened.width * opened.height > MAX_PIXELS:
            raise BadImage("The image has too many pixels.")
        image = ImageOps.exif_transpose(opened).convert("RGB")
    except BadImage:
        raise
    except Exception as error:  # damaged files fail in many ways inside Pillow
        raise BadImage("The file is not a readable photo. Use a JPEG, PNG or WebP file.") from error
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)


def rotate(image: np.ndarray, quarter_turns: int) -> np.ndarray:
    """Rotate anticlockwise by quarter turns."""
    return np.ascontiguousarray(np.rot90(image, quarter_turns))


def even_lighting(image: np.ndarray) -> np.ndarray:
    """Raise local contrast (CLAHE on lightness) so glare and shadow hide less text."""
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    lab[..., 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(lab[..., 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def crop_and_enlarge(
    image: np.ndarray, box: tuple[float, float, float, float], factor: float
) -> tuple[np.ndarray, tuple[int, int]]:
    """Cut out a region and enlarge it. Returns the crop and its top-left corner."""
    height, width = image.shape[:2]
    x0, y0 = max(0, int(box[0])), max(0, int(box[1]))
    x1, y1 = min(width, int(box[2])), min(height, int(box[3]))
    crop = image[y0:y1, x0:x1]
    enlarged = cv2.resize(crop, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
    return enlarged, (x0, y0)
