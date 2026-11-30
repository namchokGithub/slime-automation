"""Compare retry states against the same screenshot, without taking action."""

from enum import Enum

import numpy as np
from numpy.typing import NDArray

from slime_automation.vision.matching import find_templates


class RetryState(str, Enum):
    AVAILABLE = "available"
    EXHAUSTED = "exhausted"
    AMBIGUOUS = "ambiguous"
    UNKNOWN = "unknown"


def classify_retry(
    screenshot: NDArray[np.uint8],
    available: NDArray[np.uint8],
    exhausted: NDArray[np.uint8],
    threshold: float,
    *,
    roi: tuple[int, int, int, int] | None = None,
    multi_scale: bool = False,
) -> RetryState:
    matches = find_templates(
        screenshot,
        {"available": available, "exhausted": exhausted},
        threshold,
        roi,
        multi_scale=multi_scale,
    )
    names = {match.name for match in matches}
    if names == {"available"}:
        return RetryState.AVAILABLE
    if names == {"exhausted"}:
        return RetryState.EXHAUSTED
    if names:
        return RetryState.AMBIGUOUS
    return RetryState.UNKNOWN
