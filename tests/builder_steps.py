"""Shared ways to add steps in Build Flow tests."""


def add_wait(page, seconds):
    page.add_step("wait")
    page.wait_seconds.setValue(seconds)


def type_name(page, text):
    """Type a step name, as a user would."""
    page.step_name.setText(text)
    page.step_name.textEdited.emit(text)


def row_texts(row):
    """The text of a row in the step list and of every row below it."""
    texts = [row.text(0)]
    for position in range(row.childCount()):
        texts += row_texts(row.child(position))
    return texts
