"""Decode, crop, resize, and encode images for Flow Builder normalization."""

import cv2
import numpy as np
from numpy.typing import NDArray

from slime_automation.vision.matching import MatchError

_JPEG_MAGIC = b"\xff\xd8\xff"


def decode_image(data: bytes) -> NDArray[np.uint8]:
    """Decode any image format OpenCV reads (PNG, JPG, BMP) to BGR."""
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise MatchError("The file is not a readable image.")
    return image


def is_lossy(data: bytes) -> bool:
    return data.startswith(_JPEG_MAGIC)


def resize_to(image: NDArray[np.uint8], size: tuple[int, int]) -> NDArray[np.uint8]:
    width, height = size
    shrinking = width <= image.shape[1] and height <= image.shape[0]
    interpolation = cv2.INTER_AREA if shrinking else cv2.INTER_CUBIC
    return cv2.resize(image, (width, height), interpolation=interpolation)


def crop(
    image: NDArray[np.uint8], rect: tuple[int, int, int, int]
) -> NDArray[np.uint8]:
    x, y, width, height = rect
    return image[y : y + height, x : x + width].copy()


def encode_png(image: NDArray[np.uint8]) -> bytes:
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise MatchError("Could not encode the image as PNG.")
    return encoded.tobytes()
