import numpy as np

from slime_automation.engine.retry_state import RetryState, classify_retry


def test_retry_classifier_fails_closed_for_ambiguous_and_unknown():
    rng = np.random.default_rng(60)
    screen = rng.integers(0, 256, (60, 80, 3), dtype=np.uint8)
    available = screen[10:25, 10:25].copy()
    exhausted = screen[30:45, 40:55].copy()
    assert classify_retry(screen, available, exhausted, 0.99) == RetryState.AMBIGUOUS
    other = np.random.default_rng(61).integers(0, 256, (60, 80, 3), dtype=np.uint8)
    assert classify_retry(other, available, exhausted, 0.99) == RetryState.UNKNOWN
    alone = other.copy()
    alone[10:25, 10:25] = available
    assert classify_retry(alone, available, exhausted, 0.99) == RetryState.AVAILABLE
    alone = other.copy()
    alone[10:25, 10:25] = exhausted
    assert classify_retry(alone, available, exhausted, 0.99) == RetryState.EXHAUSTED
