"""Reusable Screens and Buttons: storage, step conversion, usage, and moves."""

import json

import cv2
import numpy as np
import pytest

from slime_automation.engine.dryrun import DryRunError, prepare_dry_run
from slime_automation.engine.flow_builder import (
    FlowDraft,
    LockedStep,
    VisualStep,
    from_workflow,
    required_templates,
    search_area,
    to_workflow_data,
)
from slime_automation.engine.models import Workflow
from slime_automation.storage.buttons import ButtonLibrary, ButtonUpdateError
from slime_automation.storage.flows import save_flow
from slime_automation.storage.screens import ScreenError, ScreenStore
from slime_automation.storage.templates import TemplateError, TemplateStore
from slime_automation.storage.workflows import WorkflowStore, WorkflowStoreError


def png(width=1280, height=720):
    image = np.full((height, width, 3), 60, np.uint8)
    image[: height // 2, : width // 2] = 200
    return cv2.imencode(".png", image)[1].tobytes()


@pytest.fixture
def library(tmp_path):
    return ButtonLibrary(
        ScreenStore(tmp_path / "screens"),
        TemplateStore(tmp_path / "templates"),
        WorkflowStore(tmp_path / "workflows", tmp_path / "builtin"),
    )


def add_flow(library, flow_id, *items):
    draft = FlowDraft(flow_id, flow_id, items=list(items), resolution=(1280, 720))
    return save_flow(draft, {}, library.workflows, library.templates)


def image_step(button, number=1):
    return VisualStep(
        number,
        "tap_image",
        refs={"target": button.key},
        roi=search_area(button.rect, (1280, 720)),
    )


def point_step(button, check, number=1):
    x, y, w, h = button.rect
    return VisualStep(
        number, "tap_point", point=(x + w // 2, y + h // 2), refs={"check": check.key}
    )


def test_screen_survives_reload_and_rejects_duplicate_names(library):
    screen = library.screens.create(png(), " Home ")
    (loaded,) = ScreenStore(library.screens.directory).list()
    assert loaded == screen
    assert (loaded.name, loaded.resolution, loaded.marker) == (
        "Home",
        (1280, 720),
        None,
    )
    assert loaded.path.read_bytes() == png()
    with pytest.raises(ScreenError):
        library.screens.create(png(), "HOME")


def test_replacing_a_screen_image_requires_the_same_resolution(library):
    screen = library.screens.create(png(), "Home")
    with pytest.raises(ScreenError, match="1280 × 720"):
        library.screens.replace_image(screen.id, png(640, 360))
    assert screen.path.read_bytes() == png()


def test_button_key_survives_rename_and_old_templates_still_load(library):
    old = library.templates.create(png(40, 30), "daily", "", 0.8)
    assert json.loads(
        (library.templates.directory / f"{old.id}.json").read_text(encoding="utf-8")
    ) == {"name": "daily", "category": "", "threshold": 0.8}
    screen = library.screens.create(png(), "Home")
    button = library.create(screen, "Daily", (100, 100, 40, 30), png(40, 30))
    renamed = library.rename(button, "Daily quests")
    assert renamed.key == button.key and renamed.rect == (100, 100, 40, 30)
    assert renamed.label == "Home › Daily quests"
    assert old.ref == "daily"


def test_button_does_not_clash_with_an_old_template_name(library):
    old = library.templates.create(png(40, 30), "daily", "", 0.8)
    screen = library.screens.create(png(), "Home")
    button = library.create(screen, "daily", (100, 100, 40, 30), png(40, 30))
    flow = Workflow.model_validate(
        {
            "id": "f",
            "name": "f",
            "steps": [
                {"id": "a", "action": "detect", "template": "daily"},
                {"id": "b", "action": "detect", "template": button.key},
            ],
        }
    )
    paths, _ = prepare_dry_run(flow, {}, library.templates.list())
    assert paths == {"daily": old.path, button.key: button.path}
    library.templates.delete(button.id)
    with pytest.raises(DryRunError):
        prepare_dry_run(flow, {}, library.templates.list())


def test_buttons_on_one_screen_need_distinct_names_and_centres(library):
    screen = library.screens.create(png(), "Home")
    library.create(screen, "Daily", (100, 100, 40, 30), png(40, 30))
    with pytest.raises(TemplateError, match="already"):
        library.create(screen, "daily", (300, 100, 40, 30), png(40, 30))
    with pytest.raises(TemplateError, match="centre"):
        library.create(screen, "Card", (90, 90, 60, 50), png(60, 50))


def test_search_area_adds_margin_and_stays_on_screen():
    assert search_area((500, 300, 200, 100), (1280, 720)) == (400, 250, 400, 200)
    assert search_area((0, 700, 20, 20), (1280, 720)) == (0, 660, 60, 60)


@pytest.mark.parametrize(
    "step",
    [
        VisualStep(1, "tap_image", refs={"target": "btn_a"}, roi=(1, 2, 90, 90)),
        VisualStep(
            1,
            "tap_image",
            has_check=True,
            has_next=True,
            refs={"target": "btn_a", "check": "btn_b", "next": "btn_c"},
            roi=(1, 2, 90, 90),
        ),
        VisualStep(1, "tap_image", has_next=True, refs={"next": "btn_c"}),
        VisualStep(1, "tap_point", point=(5, 6), refs={"check": "btn_b"}),
        VisualStep(1, "condition", refs={"check": "btn_a"}, roi=(1, 2, 90, 90)),
    ],
)
def test_steps_with_buttons_round_trip(step):
    draft = FlowDraft("f", "f", items=[step], max_steps=50)
    data = to_workflow_data(draft)
    assert from_workflow(Workflow.model_validate(data)) == draft
    assert not required_templates(draft) & set(step.refs.values())


def test_low_threshold_step_stays_locked():
    wait = {"id": "s01_wait", "action": "wait_for", "template": "x", "threshold": 0.7}
    tap = {
        "id": "s01_tap",
        "action": "tap_template",
        "template": "x",
        "expected_state": "x",
        "threshold": 0.7,
    }
    flow = Workflow.model_validate({"id": "f", "name": "f", "steps": [wait, tap]})
    assert all(isinstance(i, LockedStep) for i in from_workflow(flow).items)


def test_saving_a_flow_never_deletes_buttons(library):
    screen = library.screens.create(png(), "f")
    button = library.create(screen, "f__s09_target", (100, 100, 40, 30), png(40, 30))
    entry = add_flow(library, "f", image_step(button))
    draft = FlowDraft("f", "f", items=[VisualStep(2, "wait")])
    save_flow(
        draft,
        {},
        library.workflows,
        library.templates,
        entry.path,
        entry.path.read_bytes(),
    )
    assert [t.key for t in library.templates.list()] == [button.key]


def setup_moved(library):
    screen = library.screens.create(png(), "Home")
    marker = library.create(screen, "Title", (10, 10, 100, 30), png(100, 30))
    button = library.create(screen, "Daily", (500, 300, 200, 100), png(200, 100))
    nested = VisualStep(
        2,
        "condition",
        refs={"check": marker.key},
        then_steps=[
            {
                "id": "n",
                "action": "tap",
                "x": 600,
                "y": 350,
                "expected_state": marker.key,
            }
        ],
    )
    flows = [
        add_flow(library, "image", image_step(button)),
        add_flow(library, "point", point_step(button, marker), nested),
        add_flow(library, "other", point_step(marker, marker)),
    ]
    return screen, marker, button, flows


def test_moving_a_button_updates_every_flow_that_uses_it(library):
    _, _, button, flows = setup_moved(library)
    before = flows[2].path.read_bytes()
    assert {e.workflow.id for e in library.uses(button)} == {"image", "point"}
    updated = library.move(button, (700, 400, 200, 100), png(200, 100))
    assert {e.workflow.id for e in updated} == {"image", "point"}
    image = library.workflows.read(flows[0].path)
    assert [step.roi for step in image.steps] == [[600, 350, 400, 200]] * 2
    point = library.workflows.read(flows[1].path)
    assert (point.steps[1].x, point.steps[1].y) == (800, 450)
    assert (point.steps[2].then[0].x, point.steps[2].then[0].y) == (800, 450)
    assert flows[2].path.read_bytes() == before
    moved = next(t for t in library.templates.list() if t.key == button.key)
    assert moved.rect == (700, 400, 200, 100)
    assert {e.workflow.id for e in library.uses(moved)} == {"image", "point"}


def test_failed_move_names_the_flow_and_can_be_retried(library, monkeypatch):
    _, _, button, flows = setup_moved(library)
    real = library.workflows.update

    def update(path, data, expected):
        if data["id"] == "point":
            raise WorkflowStoreError("file is locked")
        return real(path, data, expected)

    monkeypatch.setattr(library.workflows, "update", update)
    with pytest.raises(ButtonUpdateError, match="point") as failure:
        library.move(button, (700, 400, 200, 100), png(200, 100))
    assert [e.workflow.id for e in failure.value.updated] == ["image"]
    stored = next(t for t in library.templates.list() if t.key == button.key)
    assert stored.rect == button.rect
    monkeypatch.undo()
    library.move(stored, (700, 400, 200, 100), png(200, 100))
    point = library.workflows.read(flows[1].path)
    assert (point.steps[1].x, point.steps[1].y) == (800, 450)


def test_buttons_and_screens_in_use_cannot_be_deleted(library):
    screen, marker, button, flows = setup_moved(library)
    screen = library.screens.update(screen.id, marker=marker.key)
    for item in (button, marker):
        with pytest.raises(TemplateError, match="point"):
            library.delete(item)
    with pytest.raises(TemplateError):
        library.delete_screen(screen)
    assert len(library.templates.list()) == 2
    for entry in flows:
        library.workflows.delete(entry.path, entry.path.read_bytes())
    library.delete(marker)
    assert library.screens.list()[0].marker is None
    library.delete_screen(library.screens.list()[0])
    assert library.templates.list() == [] and library.screens.list() == []


def test_renaming_a_screen_updates_button_labels(library):
    screen = library.screens.create(png(), "Home")
    library.create(screen, "Daily", (100, 100, 40, 30), png(40, 30))
    library.rename_screen(screen, "Lobby")
    assert [b.label for b in library.buttons(screen.id)] == ["Lobby › Daily"]
