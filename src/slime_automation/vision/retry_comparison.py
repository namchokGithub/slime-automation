"""Compare two retry templates without inferring the current game screen."""

from dataclasses import dataclass

from slime_automation.vision.matching import MatchError, score_templates


@dataclass(frozen=True)
class RetryScores:
    available_score: float | None
    exhausted_score: float | None
    available_error: str = ""
    exhausted_error: str = ""
    available_scale: float = 1.0
    exhausted_scale: float = 1.0

    def decision(self, threshold: float) -> str:
        if self.available_score is None or self.exhausted_score is None:
            return "unavailable"
        available = self.available_score >= threshold
        exhausted = self.exhausted_score >= threshold
        if available and exhausted:
            return "ambiguous"
        if available:
            return "available_only"
        if exhausted:
            return "exhausted_only"
        return "neither"


def compare_retry_image(
    screen, available, exhausted, *, multi_scale=False, cancelled=None
):
    values = []
    for name, template in (("available", available), ("exhausted", exhausted)):
        try:
            matches = score_templates(
                screen,
                {name: template},
                multi_scale=multi_scale,
                min_scale=0.2,
                cancelled=cancelled,
            )
            values.append(
                (matches[0].score, "", matches[0].scale)
                if matches
                else (None, "No usable match or canceled.", 1.0)
            )
        except MatchError as exc:
            values.append((None, str(exc), 1.0))
    a, b = values
    return RetryScores(a[0], b[0], a[1], b[1], a[2], b[2])


def evaluate_result(scores: RetryScores, expected: str, threshold: float) -> str:
    decision = scores.decision(threshold)
    if decision == "unavailable":
        return "unavailable"
    if expected == "unlabeled":
        return "not_labeled"
    if expected == "other":
        return "correct" if decision == "neither" else "false_positive"
    if decision == "ambiguous":
        return "ambiguous"
    if decision == "neither":
        return "missed"
    return "correct" if decision == expected + "_only" else "wrong"


def suggest_thresholds(rows):
    labeled = [
        (scores, expected) for scores, expected in rows if expected != "unlabeled"
    ]
    if not {"available", "exhausted"}.issubset({expected for _, expected in labeled}):
        return None
    if any(scores.decision(0.8) == "unavailable" for scores, _ in labeled):
        return None
    candidates = [
        i / 1000
        for i in range(1001)
        if all(
            evaluate_result(scores, expected, i / 1000) == "correct"
            for scores, expected in labeled
        )
    ]
    return (candidates[0], candidates[-1]) if candidates else ()
