import json

import pytest

from slime_automation.storage.workflows import WorkflowStore, WorkflowStoreError


def workflow(identifier="sample"):
    return {
        "id": identifier,
        "name": "Sample",
        "steps": [{"id": "check", "action": "detect", "template": "daily"}],
    }


def test_import_list_export_and_duplicate(tmp_path):
    root = tmp_path / "library"
    builtin = tmp_path / "builtin"
    builtin.mkdir()
    (builtin / "preset.json").write_text(
        json.dumps(workflow("preset")), encoding="utf-8"
    )
    source = tmp_path / "input.json"
    source.write_text(json.dumps(workflow()), encoding="utf-8")
    store = WorkflowStore(root, builtin)
    imported = store.import_file(source)
    assert {entry.workflow.id for entry in store.list()} == {"sample", "preset"}
    assert imported.path.parent == root
    export = tmp_path / "export.json"
    store.export_file(imported.path, export)
    assert json.loads(export.read_text(encoding="utf-8"))["id"] == "sample"
    with pytest.raises(WorkflowStoreError, match="already exists"):
        store.import_file(source)


def test_invalid_import_does_not_write_and_invalid_entries_visible(tmp_path):
    source = tmp_path / "bad.json"
    source.write_text("{broken", encoding="utf-8")
    store = WorkflowStore(tmp_path / "saved", tmp_path / "builtin")
    with pytest.raises(WorkflowStoreError):
        store.import_file(source)
    assert not (tmp_path / "saved").exists()
    (tmp_path / "saved").mkdir()
    (tmp_path / "saved" / "bad.json").write_text("{broken", encoding="utf-8")
    entry = store.list()[0]
    assert entry.workflow is None and entry.error


def test_export_revalidates_file_and_refuses_overwrite(tmp_path):
    src = tmp_path / "source.json"
    dst = tmp_path / "existing.json"
    src.write_text(json.dumps(workflow()), encoding="utf-8")
    dst.write_text("original", encoding="utf-8")
    store = WorkflowStore(tmp_path / "saved", tmp_path / "builtin")
    with pytest.raises(WorkflowStoreError, match="already exists"):
        store.export_file(src, dst)
    assert dst.read_text(encoding="utf-8") == "original"
    src.write_text("{}", encoding="utf-8")
    with pytest.raises(WorkflowStoreError):
        store.export_file(src, tmp_path / "other.json")


def test_create_update_delete_and_reject_external_changes(tmp_path):
    store = WorkflowStore(tmp_path / "saved", tmp_path / "builtin")
    created = store.create(workflow("custom"))
    original = created.path.read_bytes()
    updated_data = workflow("custom")
    updated_data["name"] = "Edited"
    updated = store.update(created.path, updated_data, original)
    assert updated.workflow.name == "Edited"
    with pytest.raises(WorkflowStoreError, match="changed"):
        store.update(created.path, workflow("custom"), original)
    with pytest.raises(WorkflowStoreError, match="changed"):
        store.delete(created.path, original)
    store.delete(created.path, created.path.read_bytes())
    assert not created.path.exists()


def test_refuse_to_modify_builtin_or_duplicate_identifier(tmp_path):
    builtin = tmp_path / "builtin"
    builtin.mkdir()
    example = builtin / "example.json"
    example.write_text(json.dumps(workflow("example")), encoding="utf-8")
    store = WorkflowStore(tmp_path / "saved", builtin)
    with pytest.raises(WorkflowStoreError, match="already exists"):
        store.create(workflow("example"))
    with pytest.raises(WorkflowStoreError, match="imported"):
        store.delete(example, example.read_bytes())
