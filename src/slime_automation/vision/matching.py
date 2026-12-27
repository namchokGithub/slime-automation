"""Template matching on BGR screenshots, without UI or device dependencies."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from math import isfinite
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
    scale: float = 1.0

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
    *,
    multi_scale: bool = False,
    early_exit: bool = False,
    cancelled: Callable[[], bool] | None = None,
) -> list[Match]:
    if not 0 <= threshold <= 1:
        raise MatchError("Threshold must be between 0 and 1.")
    return [
        match
        for match in score_templates(
            screenshot,
            templates,
            roi,
            multi_scale=multi_scale,
            stop_at=threshold if early_exit else None,
            cancelled=cancelled,
        )
        if match.score >= threshold
    ]


# The quick search looks at a smaller copy of the screen first. These values keep its
# results the same as those of a full search; see tests/test_match_speed.py.
_MIN_SMALL_SIDE = 12  # pixels of the shrunk template
_MIN_THRESHOLD = 0.6  # a lower one accepts too many places to check them again
_SMALL_MARGIN = 0.25  # how much lower the score in the smaller copy can be
_MAX_PLACES = 5


def _shrink_factor(width: int, height: int) -> int:
    """How much smaller a template can be while it keeps enough pixels."""
    side = min(width, height)
    return next((f for f in (4, 2) if side >= f * _MIN_SMALL_SIDE), 1)


def _best(
    area: NDArray[np.uint8], template: NDArray[np.uint8]
) -> tuple[float, tuple[int, int]]:
    scores = cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, position = cv2.minMaxLoc(scores)
    return float(score), position


def _quick_best(
    region: NDArray[np.uint8],
    template: NDArray[np.uint8],
    threshold: float,
    copies: dict[int, NDArray[np.uint8]],
) -> tuple[float, tuple[int, int]] | None:
    """Find likely places in a smaller copy, then check them at full size.

    The result is the first place that reaches the threshold, or None. `copies` keeps
    the smaller copies of the region. When shrinking would lose the detail of the
    template, the whole region is searched at full size.
    """
    height, width = region.shape[:2]
    th, tw = template.shape[:2]
    factor = _shrink_factor(tw, th) if threshold >= _MIN_THRESHOLD else 1
    if factor > 1:
        size = (max(1, round(tw / factor)), max(1, round(th / factor)))
        small = cv2.resize(template, size, interpolation=cv2.INTER_AREA)
        if factor not in copies:
            copies[factor] = cv2.resize(
                region,
                (max(1, width // factor), max(1, height // factor)),
                interpolation=cv2.INTER_AREA,
            )
        copy = copies[factor]
        fits = size[0] <= copy.shape[1] and size[1] <= copy.shape[0]
        if not fits or small.std() < template.std() / 2:
            factor = 1
    if factor == 1:
        found = _best(region, template)
        return found if found[0] >= threshold else None
    scores = cv2.matchTemplate(copy, small, cv2.TM_CCOEFF_NORMED)
    across, down = width / copy.shape[1], height / copy.shape[0]
    margin = 2 * factor
    for _ in range(_MAX_PLACES):
        _, score, _, (px, py) = cv2.minMaxLoc(scores)
        if score < threshold - _SMALL_MARGIN:
            break
        left = min(max(0, int(px * across) - margin), width - tw)
        top = min(max(0, int(py * down) - margin), height - th)
        area = region[top : top + th + 2 * margin, left : left + tw + 2 * margin]
        exact, (dx, dy) = _best(area, template)
        if exact >= threshold:
            return exact, (left + dx, top + dy)
        scores[max(0, py - 2) : py + 3, max(0, px - 2) : px + 3] = -1
    return None


def score_templates(
    screenshot: NDArray[np.uint8],
    templates: Mapping[str, NDArray[np.uint8]],
    roi: tuple[int, int, int, int] | None = None,
    *,
    multi_scale: bool = False,
    min_scale: float = 0.5,
    stop_at: float | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> list[Match]:
    """Return each usable template's best score, including negative values.

    With `stop_at`, the first size that reaches that score is enough, and a score below
    it can be missing or too low.
    """
    if not isfinite(min_scale) or not 0.02 <= min_scale <= 2:
        raise MatchError("Minimum scale must be 2–200% in 2% steps.")
    if abs(min_scale * 50 - round(min_scale * 50)) > 1e-9:
        raise MatchError("Minimum scale must be 2–200% in 2% steps.")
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
        if not multi_scale and (tw > w or th > h):
            raise MatchError(f"Template {name} is larger than the search region.")
        if np.all(template == template[0, 0]):
            raise MatchError(f"Template {name} has no visual detail.")
        best = None
        if multi_scale:
            raw_scales = [i / 100 for i in range(round(min_scale * 100), 201, 2)]
            if 1.0 in raw_scales:
                raw_scales.remove(1.0)
                scales: tuple[float, ...] = (1.0, *raw_scales)
            else:
                scales = tuple(raw_scales)
        else:
            scales = (1.0,)
        seen = set()
        copies: dict[int, NDArray[np.uint8]] = {}
        for scale in scales:
            if cancelled and cancelled():
                return []
            sw, sh = round(tw * scale), round(th * scale)
            if sw < 2 or sh < 2 or sw > w or sh > h or (sw, sh) in seen:
                continue
            seen.add((sw, sh))
            resized = (
                template
                if (sw, sh) == (tw, th)
                else cv2.resize(
                    template,
                    (sw, sh),
                    interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
                )
            )
            if np.all(resized == resized[0, 0]):
                continue
            if stop_at is None or scale == 1:
                score, position = _best(region, resized)
            elif found := _quick_best(region, resized, stop_at, copies):
                score, position = found
            else:
                continue
            if best is None or score > best.score:
                best = Match(
                    name,
                    (x + position[0], y + position[1], sw, sh),
                    score,
                    scale,
                )
            if stop_at is not None and best.score >= stop_at:
                break
        if not seen:
            raise MatchError(
                f"Template {name} cannot fit in the search region at the selected scales."
            )
        if best is not None:
            results.append(best)
    return sorted(results, key=lambda result: result.score, reverse=True)
