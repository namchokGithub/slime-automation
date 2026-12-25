"""The step list on Run: which step is running, and how each one ended."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from builder_steps import add_wait
from test_flow_builder_run import add_steps, finish, setup  # noqa: F401
from test_workflow_runner import FakeDevice, make_workflow

from slime_automation.engine.flow_builder import from_workflow, step_owners
from slime_automation.engine.runner import WorkflowRunner
from slime_automation.ui.pages.run import RunPage


def wait(identifier, seconds=0.01):
    return {"id": identifier, "action": "wait", "seconds": seconds}


def test_runner_reports_the_main_step_round_and_branch():
    child = make_workflow([wait("a")]).model_copy(update={"id": "child"})
    flow = make_workflow(
        [
            wait("a"),
            {"id": "l", "action": "loop", "count": 2, "steps": [wait("b")]},
            {
                "id": "c",
                "action": "condition",
                "template": "missing",
                "then": [wait("d")],
                "otherwise": [
                    {"id": "r", "action": "run_workflow", "workflow": "child"}
                ],
            },
            wait("e"),
        ]
    )
    events = []
    runner = WorkflowRunner(
        FakeDevice(), {"child": child}, poll_interval=0.01, on_progress=events.append
    )
    runner.run(flow, "dev1", dry_run=False)
    seen = [
        (event.index, event.step.id, [(s.id, n) for s, n in event.within])
        for event in events
    ]
    assert seen == [
        (0, "a", []),
        (1, "l", []),
        (1, "b", [("l", 1)]),
        (1, "b", [("l", 2)]),
        (2, "c", []),
        (2, "c", [("c", 0)]),
        (2, "r", [("c", 0)]),
        # The called flow also has a step "a", but it belongs to main step 2.
        (2, "a", [("c", 0), ("r", 0)]),
        (3, "e", []),
    ]


def test_step_owners_groups_the_two_engine_steps_of_a_tap(setup):  # noqa: F811
    _, builder, _, _ = setup
    add_steps(builder, 1)
    add_wait(builder, 0.01)
    assert builder.save()
    flow = builder.workflows.read(builder.entry_path)
    assert len(flow.steps) == 3
    assert step_owners(from_workflow(flow)) == [0, 0, 1]


@pytest.fixture
def run(setup):  # noqa: F811
    app, builder, adapter, _ = setup
    add_steps(builder, 2)
    add_wait(builder, 0.01)
    assert builder.save()
    page = RunPage(builder)
    page.resize(900, 600)
    page.show()
    app.processEvents()
    yield app, builder, adapter, page
    page.close()
    page.deleteLater()


def states(page):
    return [row.state for row in page.steps.rows]


def test_steps_are_listed_before_a_run(run):
    _, _, _, page = run
    assert states(page) == ["pending"] * 3
    titles = [row.title.text() for row in page.steps.rows]
    assert titles[0].startswith("01 · Tap")
    assert titles[2].startswith("03 · Wait")
    assert not page.steps.rows[0].image.pixmap().isNull()
    assert page.steps.rows[2].image.pixmap().isNull()


def test_a_completed_run_marks_every_step_and_keeps_the_result(run):
    app, builder, _, page = run
    page.start()
    finish(app, builder)
    assert states(page) == ["success"] * 3
    assert all(row.time.text().endswith(" s") for row in page.steps.rows)
    assert "3 of 3 steps" in page.activity.text()
    page.hide()
    page.show()  # opening the page again keeps the last result
    assert states(page) == ["success"] * 3
    page.start()
    assert states(page) == ["pending"] * 3
    finish(app, builder)


def test_a_failed_run_marks_the_step_that_failed(run):
    app, builder, adapter, page = run
    original = adapter.detect

    def detect(serial, template, threshold, roi=None):
        if "s02" in template:
            raise RuntimeError("screen lost")
        return original(serial, template, threshold, roi)

    adapter.detect = detect
    page.start()
    finish(app, builder)
    assert states(page) == ["success", "error", "pending"]
    assert "Step 2 of 3" in page.activity.text()
    assert "screen lost" in page.activity.text()
    assert page.failure_image.isVisible()


def test_a_failure_before_the_first_step_blames_no_step(run):
    app, builder, adapter, page = run
    adapter.size = (720, 1280)
    page.start()
    finish(app, builder)
    assert states(page) == ["pending"] * 3
    assert "made for 1280 × 720" in page.activity.text()


def test_a_stopped_run_marks_the_step_it_stopped_in(run):
    app, builder, adapter, page = run
    adapter.delay = 0.3
    page.start()
    while page.steps.current is None:
        app.processEvents()
    assert states(page)[0] == "running"
    assert "Step 1 of 3" in page.activity.text()
    page.stop_button.click()
    finish(app, builder)
    assert states(page) == ["stopped", "pending", "pending"]


def test_choosing_another_flow_clears_the_last_result(run):
    app, builder, _, page = run
    page.start()
    finish(app, builder)
    builder.new_flow("weekly", "Weekly")
    add_wait(builder, 0.01)
    builder.save()
    page.refresh()
    assert states(page) == ["success"] * 3
    page.flows.setCurrentRow(0)  # the flow that was saved last
    assert states(page) == ["pending"]
    assert page.result.text() == "Idle"
    assert page.elapsed.text() == ""


def test_a_run_started_in_build_flow_selects_that_flow(run):
    app, builder, _, page = run
    builder.new_flow("weekly", "Weekly")
    add_wait(builder, 0.01)
    builder.run_flow()
    finish(app, builder)
    assert page.flows.currentItem().text() == "Weekly"
    assert states(page) == ["success"]


def test_testing_one_step_leaves_the_flow_list_clean(run):
    app, builder, _, page = run
    builder.test_step(0)
    finish(app, builder)
    assert states(page) == ["pending"] * 3
    assert page.result.text() == "Idle"


def test_repeat_and_condition_say_where_they_are(setup):  # noqa: F811
    app, builder, _, _ = setup
    add_steps(builder, 1)
    assert builder.save()
    template = builder.templates.list()[0].ref
    data = builder.workflows.read(builder.entry_path).model_dump(mode="json")
    data["steps"] += [
        {"id": "s02_loop", "action": "loop", "count": 3, "steps": [wait("x")]},
        {
            "id": "s03_cond",
            "action": "condition",
            "template": template,
            "then": [wait("y")],
            "otherwise": [],
        },
    ]
    builder.workflows.update(
        builder.entry_path, data, builder.entry_path.read_bytes()
    )
    page = RunPage(builder)
    page.start()
    finish(app, builder)
    assert states(page) == ["success"] * 3
    assert page.steps.rows[1].detail.text() == "Round 3 of 3"
    assert page.steps.rows[2].detail.text() == "Then"
    page.close()


def test_the_failed_step_stays_in_view_in_a_small_window(setup):  # noqa: F811
    app, builder, _, _ = setup
    for _ in range(8):
        add_wait(builder, 0.01)
    add_steps(builder, 1)
    assert builder.save()
    page = RunPage(builder)
    page.resize(680, 380)
    page.show()
    app.processEvents()
    builder._adapter(
        {}
    ).detect = lambda *_args: (_ for _ in ()).throw(RuntimeError("screen lost"))
    page.start()
    finish(app, builder)
    app.processEvents()
    failed = page.steps.rows[-1]
    assert failed.state == "error"
    assert not failed.visibleRegion().isEmpty()
    assert "Step 9 of 9 (Tap" in page.activity.text()
    page.close()
