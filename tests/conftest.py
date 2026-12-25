"""Shared test setup."""

import gc

import pytest


@pytest.fixture(scope="session", autouse=True)
def delete_windows_before_exit():
    """Delete the windows that tests leave open, while Qt still works.

    Otherwise PySide deletes them in no fixed order when Python exits, which
    sometimes crashes the process after every test has passed.
    """
    yield
    import shiboken6
    from PySide6.QtWidgets import QApplication

    if QApplication.instance() is None:
        return
    for widget in QApplication.topLevelWidgets():
        # A popup or dialog with a parent is deleted with it, in the order Qt needs.
        if shiboken6.isValid(widget) and widget.parentWidget() is None:
            shiboken6.delete(widget)
    gc.collect()
