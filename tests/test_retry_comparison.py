import numpy as np

from slime_automation.vision.retry_comparison import (
    RetryScores,
    compare_retry_image,
    evaluate_result,
    suggest_thresholds,
)


def test_compare_returns_both_scores_and_ambiguous_without_losing_details():
    image = np.random.default_rng(31).integers(0, 256, (50, 70, 3), dtype=np.uint8)
    icon = image[10:25, 20:35].copy()
    result = compare_retry_image(image, icon, icon, multi_scale=False)
    assert result.available_score >= 0.99
    assert result.exhausted_score >= 0.99
    assert result.decision(0.8) == "ambiguous"
    assert evaluate_result(result, "available", 0.8) == "ambiguous"


def test_invalid_template_never_claims_single_state():
    image = np.random.default_rng(32).integers(0, 256, (50, 70, 3), dtype=np.uint8)
    result = compare_retry_image(
        image, image[10:25, 20:35], np.zeros((5, 5, 3), dtype=np.uint8)
    )
    assert result.available_score >= 0.99
    assert result.exhausted_score is None
    assert result.decision(0.8) == "unavailable"
    assert result.exhausted_error


def test_threshold_guidance_requires_both_labels_and_uses_strict_negative_boundary():
    a = RetryScores(0.91, 0.72)
    b = RetryScores(0.76, 0.94)
    assert suggest_thresholds([(a, "available")]) is None
    assert suggest_thresholds([(a, "available"), (b, "exhausted")]) == (0.761, 0.91)
    assert evaluate_result(a, "available", 0.72) == "ambiguous"
    assert evaluate_result(b, "exhausted", 0.8) == "correct"
    assert evaluate_result(a, "other", 0.8) == "false_positive"


def test_inseparable_scores_do_not_recommend_threshold():
    a = RetryScores(0.82, 0.91)
    b = RetryScores(0.85, 0.84)
    assert suggest_thresholds([(a, "available"), (b, "exhausted")]) == ()
