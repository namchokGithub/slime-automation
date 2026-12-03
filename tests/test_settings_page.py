import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from slime_automation.ui.pages.settings import SettingsPage
from slime_automation.ui.widgets.notifications import NotificationHost


def test_settings_save_reload_and_invalid_file(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "preferences.json"
    page = SettingsPage(path)
    page.poll.setValue(0.5)
    page.multiscale.setChecked(False)
    page.save()
    again = SettingsPage(path)
    assert again.poll.value() == 0.5
    assert not again.multiscale.isChecked()
    path.write_text("{bad", encoding="utf-8")
    bad = SettingsPage(path)
    assert bad.poll.value() == 0.25
    assert bad.multiscale.isChecked()
    page.close()
    again.close()
    bad.close()
    app.processEvents()


def test_settings_preserve_template_threshold_and_step_timeout(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "prefs.json"
    page = SettingsPage(path)
    page.default_threshold.setValue(0.91)
    page.action_timeout.setValue(45)
    page.save()
    restored = SettingsPage(path)
    assert restored.default_threshold.value() == 0.91
    assert restored.action_timeout.value() == 45
    page.close()
    restored.close()
    app.processEvents()


def test_saving_preferences_preserves_unrelated_settings(tmp_path):
    import json

    app = QApplication.instance() or QApplication([])
    path = tmp_path / "prefs.json"
    path.write_text(
        json.dumps(
            {"custom_option": "keep", "poll_interval": 0.25, "multi_scale": True}
        ),
        encoding="utf-8",
    )
    page = SettingsPage(path)
    page.poll.setValue(0.5)
    page.save()
    assert json.loads(path.read_text(encoding="utf-8"))["custom_option"] == "keep"
    page.close()
    app.processEvents()


def test_retry_default_persists_and_rejects_invalid_values(tmp_path):
    import json

    from slime_automation.ui.pages.settings import read_retry_default

    app = QApplication.instance() or QApplication([])
    path = tmp_path / "prefs.json"
    page = SettingsPage(path)
    page.default_retry.setValue(3)
    page.save()
    assert read_retry_default(path) == 3
    assert SettingsPage(path).default_retry.value() == 3
    for invalid in (-1, 11, True, 1.5, "3"):
        path.write_text(json.dumps({"default_retry_limit": invalid}), encoding="utf-8")
        assert read_retry_default(path) == 0
    page.close()
    app.processEvents()


def test_save_notifies_success(tmp_path):
    app = QApplication.instance() or QApplication([])
    page = SettingsPage(tmp_path / "preferences.json")
    host = NotificationHost(page)
    page.save()
    (bar,) = host.bars()
    assert bar.level == "success"
    assert bar.text == page.status.text()
    page.close()
    app.processEvents()
