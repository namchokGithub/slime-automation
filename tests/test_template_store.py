import cv2
import numpy as np
import pytest

from slime_automation.storage.templates import TemplateError, TemplateStore


def png():
    ok, data = cv2.imencode(".png", np.arange(1200, dtype=np.uint8).reshape(20, 20, 3))
    assert ok
    return data.tobytes()


def test_create_update_delete_and_reopen(tmp_path):
    store = TemplateStore(tmp_path)
    item = store.create(png(), "Daily", "Quests", 0.87)
    assert item.path.exists()
    assert store.list()[0].name == "Daily"
    edited = store.update(item.id, "Daily menu", "Menus", 0.93)
    assert edited.path.read_bytes() == png()
    assert TemplateStore(tmp_path).list()[0].threshold == 0.93
    store.delete(item.id)
    assert store.list() == []
    assert not item.path.exists()


def test_reject_invalid_data_and_unsafe_id(tmp_path):
    store = TemplateStore(tmp_path)
    for name, threshold in [("", 0.8), ("test", 2)]:
        with pytest.raises(TemplateError):
            store.create(png(), name, "cat", threshold)
    with pytest.raises(TemplateError):
        store.create(b"invalid", "test", "", 0.8)
    with pytest.raises(TemplateError):
        store.delete("../outside")


def test_invalid_metadata_does_not_crash_library(tmp_path):
    store = TemplateStore(tmp_path)
    item = store.create(png(), "Daily", "Quest", 0.8)
    (tmp_path / f"{item.id}.json").write_text(
        '{"name": 123, "category": [], "threshold": 0.8}', encoding="utf-8"
    )
    assert store.list() == []


def test_replace_template_image(tmp_path):
    store = TemplateStore(tmp_path)
    item = store.create(png(), "Daily", "Quest", 0.8)
    changed = cv2.imencode(".png", np.arange(300, dtype=np.uint8).reshape(10, 10, 3))[
        1
    ].tobytes()
    store.replace_image(item.id, changed)
    assert item.path.read_bytes() == changed
    with pytest.raises(TemplateError):
        store.replace_image(item.id, b"bad")
    assert item.path.read_bytes() == changed
