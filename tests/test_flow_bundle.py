"""Copy, delete, export, and import flows together with their images."""

import json
import zipfile
from pathlib import Path

import cv2
import numpy as np
import pytest

from slime_automation.engine.dryrun import prepare_dry_run
from slime_automation.storage.bundles import (
    BundleError,
    export_bundle,
    import_bundle,
)
from slime_automation.storage.buttons import ButtonLibrary
from slime_automation.storage.flows import FlowSaveError, delete_flow, duplicate_flow
from slime_automation.storage.screens import ScreenStore
from slime_automation.storage.templates import TemplateStore
from slime_automation.storage.workflows import WorkflowStore


def png(width=1280, height=720, shade=60):
    image = np.full((height, width, 3), shade, np.uint8)
    return cv2.imencode(".png", image)[1].tobytes()


class Machine:
    def __init__(self, root: Path) -> None:
        self.workflows = WorkflowStore(root / "workflows", root / "builtin")
        self.templates = TemplateStore(root / "templates")
        self.screens = ScreenStore(root / "screens")
        self.library = ButtonLibrary(self.screens, self.templates, self.workflows)

    @property
    def stores(self):
        return self.workflows, self.templates, self.screens

    def flows(self):
        return {e.workflow.id: e.workflow for e in self.workflows.list()}

    def files(self):
        return sorted(
            (p.parent.name, p.name, p.read_bytes())
            for store in self.stores
            for p in store.directory.glob("*")
        )

    def ready(self, flow_id):
        """Every image and flow the run needs is here."""
        flows = self.flows()
        return prepare_dry_run(flows[flow_id], flows, self.templates.list())


def tap(identifier, template, state=None):
    return {
        "id": identifier,
        "action": "tap_template",
        "template": template,
        "expected_state": state or template,
    }


@pytest.fixture
def here(tmp_path):
    """`main` runs `daily`, which uses a Button and an image of its own."""
    machine = Machine(tmp_path / "here")
    screen = machine.screens.create(png(), "Home")
    daily = machine.library.create(screen, "Daily", (100, 100, 40, 30), png(40, 30, 1))
    title = machine.library.create(screen, "Title", (10, 10, 50, 20), png(50, 20, 2))
    machine.screens.update(screen.id, marker=title.key)
    machine.templates.create(png(20, 20, 3), "daily__s02_target", "daily", 0.8)
    machine.workflows.create(
        {
            "id": "daily",
            "name": "Daily",
            "steps": [
                tap("s01_tap", daily.key),
                {
                    "id": "s03_loop",
                    "action": "loop",
                    "count": 2,
                    "steps": [tap("inner", "daily__s02_target")],
                },
            ],
        }
    )
    machine.workflows.create(
        {
            "id": "main",
            "name": "Main",
            "steps": [{"id": "s01_flow", "action": "run_workflow", "workflow": "daily"}],
        }
    )
    return machine


@pytest.fixture
def bundle(here, tmp_path):
    path = tmp_path / "main.zip"
    export_bundle(here.flows()["main"], path, *here.stores)
    return path


def test_an_exported_flow_can_run_on_another_computer(here, bundle, tmp_path):
    there = Machine(tmp_path / "there")
    result = import_bundle(bundle, *there.stores)
    assert result.entry.workflow.id == "main"
    assert there.flows() == here.flows()
    there.ready("main")
    (screen,) = there.screens.list()
    assert screen.name == "Home"
    buttons = {b.name: b for b in there.library.buttons(screen.id)}
    assert buttons.keys() == {"Daily", "Title"}
    assert screen.marker == buttons["Title"].key
    assert buttons["Daily"].rect == (100, 100, 40, 30)


def test_importing_the_same_file_again_changes_nothing(bundle, tmp_path):
    there = Machine(tmp_path / "there")
    first = import_bundle(bundle, *there.stores)
    before = there.files()
    again = import_bundle(bundle, *there.stores)
    assert there.files() == before
    assert again.already_here and not first.already_here
    assert again.entry.path == first.entry.path


def test_import_keeps_a_changed_flow_and_adds_a_copy(here, bundle, tmp_path):
    there = Machine(tmp_path / "there")
    import_bundle(bundle, *there.stores)
    entry = next(e for e in there.workflows.list() if e.workflow.id == "daily")
    changed = entry.workflow.model_dump(mode="json") | {"timeout": 99.0}
    there.workflows.update(entry.path, changed, entry.path.read_bytes())

    result = import_bundle(bundle, *there.stores)
    flows = there.flows()
    assert flows["daily"].timeout == 99
    # The caller must run the imported version, so it is copied as well.
    assert result.entry.workflow.id == "main_2"
    assert result.entry.workflow.name == "Main (2)"
    assert flows["main_2"].steps[0].workflow == "daily_2"
    assert flows["daily_2"].steps[1].steps[0].template == "daily_2__s02_target"
    assert len(there.screens.list()) == 1
    there.ready("main_2")


def test_import_does_not_change_a_moved_button(here, bundle, tmp_path):
    there = Machine(tmp_path / "there")
    import_bundle(bundle, *there.stores)
    (screen,) = there.screens.list()
    daily = next(b for b in there.library.buttons(screen.id) if b.name == "Daily")
    there.library.move(daily, (300, 300, 40, 30), png(40, 30, 9))

    result = import_bundle(bundle, *there.stores)
    assert {s.name for s in there.screens.list()} == {"Home", "Home (2)"}
    kept = next(b for b in there.library.buttons(screen.id) if b.name == "Daily")
    assert kept.rect == (300, 300, 40, 30)
    paths, _ = there.ready(result.entry.workflow.id)
    assert png(40, 30, 1) in {p.read_bytes() for p in paths.values()}


def test_import_does_not_replace_another_template_with_the_same_name(here, tmp_path):
    here.templates.create(png(20, 20, 4), "shared", "", 0.8)
    here.workflows.create(
        {"id": "one", "name": "One", "steps": [tap("a", "shared")]}
    )
    path = tmp_path / "one.zip"
    export_bundle(here.flows()["one"], path, *here.stores)
    there = Machine(tmp_path / "there")
    other = there.templates.create(png(20, 20, 5), "shared", "", 0.8)
    import_bundle(path, *there.stores)
    assert other.path.read_bytes() == png(20, 20, 5)
    paths, _ = there.ready("one")
    assert [p.read_bytes() for p in paths.values()] == [png(20, 20, 4)]


def test_a_failed_import_leaves_nothing_behind(bundle, tmp_path, monkeypatch):
    there = Machine(tmp_path / "there")
    create = there.workflows.create

    def fail(data):
        if data["id"] == "main":
            raise OSError("disk full")
        return create(data)

    monkeypatch.setattr(there.workflows, "create", fail)
    with pytest.raises(BundleError, match="disk full"):
        import_bundle(bundle, *there.stores)
    assert there.files() == []


def rewrite(source, target, change):
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(target, "w") as new:
        for name in old.namelist():
            data = change(name, old.read(name))
            if data is not None:
                new.writestr(name, data)


@pytest.mark.parametrize(
    "change",
    [
        lambda name, data: None if name.startswith("templates/") else data,
        lambda name, data: None if name.startswith("screens/") else data,
        lambda name, data: None if name == "bundle.json" else data,
        lambda name, data: b"{}" if name.startswith("workflows/") else data,
        lambda name, data: b"not a png" if name.endswith(".png") else data,
        lambda name, data: (
            json.dumps(json.loads(data) | {"version": 99}).encode()
            if name == "bundle.json"
            else data
        ),
    ],
)
def test_incomplete_or_damaged_files_are_refused(bundle, tmp_path, change):
    broken = tmp_path / "broken.zip"
    rewrite(bundle, broken, change)
    there = Machine(tmp_path / "there")
    with pytest.raises(BundleError):
        import_bundle(broken, *there.stores)
    assert there.files() == []


def test_other_files_are_refused(tmp_path):
    path = tmp_path / "notes.zip"
    path.write_text("hello")
    with pytest.raises(BundleError):
        import_bundle(path, *Machine(tmp_path / "there").stores)


def test_paths_outside_the_library_are_ignored(bundle, tmp_path):
    with zipfile.ZipFile(bundle, "a") as archive:
        archive.writestr("../../escaped.png", b"x")
        archive.writestr("templates/../../escaped.json", b"x")
    import_bundle(bundle, *Machine(tmp_path / "there").stores)
    assert not list(tmp_path.rglob("escaped*"))


def test_export_refuses_a_flow_with_a_missing_image(here, tmp_path):
    here.workflows.create({"id": "bad", "name": "Bad", "steps": [tap("a", "gone")]})
    path = tmp_path / "bad.zip"
    with pytest.raises(BundleError, match="gone"):
        export_bundle(here.flows()["bad"], path, *here.stores)
    assert not path.exists()


def test_a_duplicate_has_its_own_images(here):
    entry = duplicate_flow(
        here.flows()["daily"], "copy", "Copy", here.workflows, here.templates
    )
    assert entry.workflow.steps[1].steps[0].template == "copy__s02_target"
    source = next(e for e in here.workflows.list() if e.workflow.id == "main")
    here.workflows.delete(source.path, source.path.read_bytes())
    daily = next(e for e in here.workflows.list() if e.workflow.id == "daily")
    delete_flow(daily, daily.path.read_bytes(), here.workflows, here.templates)
    here.ready("copy")
    assert "daily__s02_target" not in {t.name for t in here.templates.list()}


def test_a_flow_that_another_flow_runs_cannot_be_deleted(here):
    daily = next(e for e in here.workflows.list() if e.workflow.id == "daily")
    before = here.files()
    with pytest.raises(FlowSaveError, match="Main"):
        delete_flow(daily, daily.path.read_bytes(), here.workflows, here.templates)
    assert here.files() == before


def test_delete_keeps_images_that_another_flow_uses(here):
    here.workflows.create(
        {"id": "old_copy", "name": "Old copy", "steps": [tap("a", "daily__s02_target")]}
    )
    for flow_id in ("main", "daily"):
        entry = next(e for e in here.workflows.list() if e.workflow.id == flow_id)
        delete_flow(entry, entry.path.read_bytes(), here.workflows, here.templates)
    here.ready("old_copy")
