"""Shared ways to add steps in Build Flow tests."""


def add_wait(page, seconds):
    page.add_step("wait")
    page.wait_seconds.setValue(seconds)


def type_name(page, text):
    """Type a step name, as a user would."""
    page.step_name.setText(text)
    page.step_name.textEdited.emit(text)
