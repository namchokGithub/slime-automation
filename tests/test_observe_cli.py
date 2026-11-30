import pytest

from slime_automation.engine.observe import (
    ObservationError,
    load_observation,
    resolve_templates,
)
from slime_automation.storage.templates import Template


def test_resolve_requires_exact_single_matching_template(tmp_path):
    flow = load_observation("result_exhausted")
    record = lambda name: Template(name, name, "", 0.8, tmp_path / (name + ".png"))
    with pytest.raises(ObservationError, match="retry_exhausted"):
        resolve_templates(flow, [record("battle_result")])
    with pytest.raises(ObservationError, match="multiple"):
        resolve_templates(
            flow,
            [
                record("battle_result"),
                record("retry_exhausted"),
                record("RETRY_EXHAUSTED"),
            ],
        )
    paths = resolve_templates(
        flow, [record("battle_result"), record("retry_exhausted")]
    )
    assert set(paths) == {"battle_result", "retry_exhausted"}


def test_unknown_observation_is_rejected():
    with pytest.raises(ObservationError):
        load_observation("../other")
