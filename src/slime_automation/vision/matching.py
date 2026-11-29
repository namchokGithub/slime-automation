"""Template matching on BGR screenshots, without UI or device dependencies."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray


class MatchError(ValueError):
    """An image or matching parameter is invalid."""


@dataclass(frozen=True)
class Match:
    name: str
    bounds: tuple[int, int, int, int]
    score: float

    @property
    def center(self) -> tuple[int, int]:
        x, y, width, height = self.bounds
        return x + width // 2, y + height // 2


def decode_png(data: bytes) -> NDArray[np.uint8]:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise MatchError("Image must be a valid PNG.")
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise MatchError("Image must be a valid PNG.")
    return image


def load_png(path: Path) -> NDArray[np.uint8]:
    try:
        return decode_png(path.read_bytes())
    except OSError as exc:
        raise MatchError(f"Cannot read image: {exc}") from exc


def find_templates(
    screenshot: NDArray[np.uint8],
    templates: Mapping[str, NDArray[np.uint8]],
    threshold: float = 0.8,
    roi: tuple[int, int, int, int] | None = None,
) -> list[Match]:
    if not 0 <= threshold <= 1:
        raise MatchError("Threshold must be between 0 and 1.")
    if (
        screenshot.dtype != np.uint8
        or screenshot.ndim != 3
        or screenshot.shape[2] != 3
        or not screenshot.size
    ):
        raise MatchError("Screenshot must be a non-empty 8-bit color image.")
    height, width = screenshot.shape[:2]
    x, y, w, h = roi if roi is not None else (0, 0, width, height)
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
        raise MatchError("ROI must be a non-empty rectangle inside the screenshot.")
    region = screenshot[y : y + h, x : x + w]
    results = []
    for name, template in templates.items():
        if (
            template.dtype != np.uint8
            or template.ndim != 3
            or template.shape[2] != 3
            or not template.size
        ):
            raise MatchError(f"Invalid template: {name}.")
        th, tw = template.shape[:2]
        if tw > w or th > h:
            raise MatchError(f"Template {name} is larger than the search region.")
        if np.all(template == template[0, 0]):
            raise MatchError(f"Template {name} has no visual detail.")
        scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, position = cv2.minMaxLoc(scores)
        if score >= threshold:
            results.append(
                Match(name, (x + position[0], y + position[1], tw, th), float(score))
            )
    return sorted(results, key=lambda result: result.score, reverse=True)
