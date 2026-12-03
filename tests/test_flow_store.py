import json

import cv2
import numpy as np
import pytest

from slime_automation.engine.flow_builder import FlowDraft, VisualStep
from slime_automation.storage.flows import (
    FlowSaveError,
    remove_temp_templates,
    save_flow,
    write_temp_templates,
)
from slime_automation.storage.templates import TemplateStore
from slime_automation.storage.workflows import WorkflowStore
from slime_automation.ui.pages.settings import (
    read_target_resolution,
    write_target_resolution,
)


def png(width=20, height=10, value=0):
    return cv2.imencode(".png", np.full((height, width, 3), value, np.uint8))[
        1
    ].tobytes()


@pytest.fixture
def stores(tmp_path):
    builtin = tmp_path / "builtin"
    builtin.mkdir()
    return (
        WorkflowStore(tmp_path / "workflows", builtin),
        TemplateStore(tmp_path / "templates"),
    )


def draft(*numbers, flow_id="f"):
    return FlowDraft(
        flow_id=flow_id,
        name="Flow",
        items=[VisualStep(number=n, kind="tap_image") for n in numbers],
    )


def names(templates):
    return sorted((t.name, t.category) for t in templates.list())


def test_save_new_flow_writes_templates_and_workflow(stores):
    workflows, templates = stores
    entry = save_flow(draft(1), {"f__s01_target": png()}, workflows, templates)
    assert names(templates) == [("f__s01_target", "f")]
    assert WorkflowStore.read(entry.path).id == "f"


def test_resave_removes_unreferenced_templates(stores):
    workflows, templates = stores
    templates.create(png(), "manual", "other", 0.8)
    entry = save_flow(
        draft(1, 2),
        {"f__s01_target": png(), "f__s02_target": png()},
        workflows,
        templates,
    )
    entry = save_flow(
        draft(1), {}, workflows, templates, entry.path, entry.path.read_bytes()
    )
    assert names(templates) == [("f__s01_target", "f"), ("manual", "other")]
    assert [s.id for s in WorkflowStore.read(entry.path).steps] == [
        "s01_wait",
        "s01_tap",
    ]


def test_resave_replaces_image(stores):
    workflows, templates = stores
    entry = save_flow(draft(1), {"f__s01_target": png()}, workflows, templates)
    save_flow(
        draft(1),
        {"f__s01_target": png(30, 30)},
        workflows,
        templates,
        entry.path,
        entry.path.read_bytes(),
    )
    (record,) = templates.list()
    assert cv2.imread(str(record.path)).shape == (30, 30, 3)


def test_name_used_outside_flow_blocks_save(stores):
    workflows, templates = stores
    templates.create(png(), "f__s01_target", "manual", 0.8)
    with pytest.raises(FlowSaveError, match="outside this flow"):
        save_flow(draft(1), {"f__s01_target": png()}, workflows, templates)
    assert workflows.list() == []


def test_missing_image_blocks_save(stores):
    workflows, templates = stores
    with pytest.raises(FlowSaveError, match="Missing image"):
        save_flow(draft(1), {}, workflows, templates)


def test_workflow_failure_rolls_back_new_templates(stores):
    workflows, templates = stores
    save_flow(draft(1), {"f__s01_target": png()}, workflows, templates)
    before = names(templates)
    with pytest.raises(FlowSaveError):
        save_flow(draft(2), {"f__s02_target": png()}, workflows, templates)
    assert names(templates) == before


def test_temp_templates_cleanup(tmp_path):
    paths = write_temp_templates({"a": png(), "b": png()}, tmp_path / "tmp")
    assert all(path.is_file() for path in paths.values())
    remove_temp_templates(paths)
    assert not any(path.exists() for path in paths.values())


def test_target_resolution_round_trip(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"theme": "light"}), encoding="utf-8")
    write_target_resolution(path, (1280, 720))
    assert read_target_resolution(path) == (1280, 720)
    assert json.loads(path.read_text(encoding="utf-8"))["theme"] == "light"
    path.write_text("{", encoding="utf-8")
    assert read_target_resolution(path) is None
    path.write_text(json.dumps({"target_resolution": [0, 5]}), encoding="utf-8")
    assert read_target_resolution(path) is None
    assert read_target_resolution(tmp_path / "missing.json") is None


def test_target_resolution_never_overwrites_corrupt_settings(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{broken", encoding="utf-8")
    write_target_resolution(path, (1280, 720))
    assert path.read_text(encoding="utf-8") == "{broken"


def test_save_keeps_manual_templates_in_flow_category(stores):
    workflows, templates = stores
    templates.create(png(), "start_button", "f", 0.8)
    save_flow(draft(1), {"f__s01_target": png()}, workflows, templates)
    assert ("start_button", "f") in names(templates)


def test_save_keeps_templates_used_by_locked_steps(stores):
    from slime_automation.engine.flow_builder import LockedStep

    workflows, templates = stores
    templates.create(png(), "f__s07_target", "f", 0.8)
    flow = draft(1)
    flow.items.append(
        LockedStep(
            {
                "id": "repeat",
                "action": "loop",
                "count": 1,
                "steps": [
                    {
                        "id": "look",
                        "action": "detect",
                        "template": "f__s07_target",
                        "threshold": 0.8,
                    }
                ],
            }
        )
    )
    save_flow(flow, {"f__s01_target": png()}, workflows, templates)
    assert ("f__s07_target", "f") in names(templates)


def test_name_used_outside_flow_is_case_insensitive(stores):
    workflows, templates = stores
    templates.create(png(), "F__S01_TARGET", "manual", 0.8)
    with pytest.raises(FlowSaveError, match="outside this flow"):
        save_flow(draft(1), {"f__s01_target": png()}, workflows, templates)


def test_partial_save_reports_entry(stores, monkeypatch):
    from slime_automation.storage.flows import FlowPartialSave
    from slime_automation.storage.templates import TemplateError

    workflows, templates = stores
    entry = save_flow(draft(1), {"f__s01_target": png()}, workflows, templates)

    def locked(*args):
        raise TemplateError("file is locked")

    monkeypatch.setattr(templates, "replace_image", locked)
    with pytest.raises(FlowPartialSave) as caught:
        save_flow(
            draft(1),
            {"f__s01_target": png(30, 30)},
            workflows,
            templates,
            entry.path,
            entry.path.read_bytes(),
        )
    assert caught.value.entry.path == entry.path
