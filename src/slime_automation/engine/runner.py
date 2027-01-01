"""Synchronous, cancellable workflow runner, independent of the GUI."""

import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from slime_automation.engine.device_lock import DeviceLocks
from slime_automation.engine.models import (
    Condition,
    Detect,
    Loop,
    PressKey,
    Retry,
    RunWorkflow,
    Stop,
    Swipe,
    Tap,
    TapCenter,
    TapTemplate,
    Wait,
    WaitFor,
    Workflow,
    WorkflowStep,
)

logger = logging.getLogger("slime_automation.engine")


class WorkflowError(RuntimeError):
    """Workflow stopped because a safety condition or step failed."""


class WorkflowTimeout(WorkflowError):
    """A time limit ended: of the run, a called workflow, or one step."""


class ImageNotFound(WorkflowError):
    """A step did not find its image. Only a retry goes on after this."""


class WorkflowStopped(WorkflowError):
    """The user requested cancellation."""


@dataclass(frozen=True)
class DetectionEvent:
    step_id: str
    action: str
    template: str
    status: str
    threshold: float
    count: int
    center: tuple[int, int] | None = None
    role: str = "template"


@dataclass(frozen=True)
class StepProgress:
    """Where a run is.

    `index` is the position in the main workflow's steps. `step` is the engine step
    that started, which may be nested. `within` lists the steps around it, outermost
    first, each with a number: the round of a loop or a retry, 1 or 0 for a
    condition's Then or Else, and 0 for a called workflow. A condition is reported again, inside itself,
    once its branch is known.
    """

    index: int
    step: WorkflowStep
    within: tuple[tuple[WorkflowStep, int], ...] = ()


class DeviceAdapter(Protocol):
    def detect(
        self,
        serial: str,
        template: str,
        threshold: float,
        roi: tuple[int, int, int, int] | None = None,
    ) -> tuple[int, int] | None: ...
    def tap(self, serial: str, x: int, y: int) -> None: ...
    def swipe(
        self, serial: str, x1: int, y1: int, x2: int, y2: int, duration: int
    ) -> None: ...
    def press_key(self, serial: str, key: str) -> None: ...
    def is_connected(self, serial: str) -> bool: ...
    def screen_size(self, serial: str) -> tuple[int, int]: ...


class WorkflowRunner:
    def __init__(
        self,
        device: DeviceAdapter,
        workflows: Mapping[str, Workflow] | None = None,
        *,
        poll_interval: float = 0.25,
        on_step: Callable[[str, str, int], None] | None = None,
        on_detection: Callable[[DetectionEvent], None] | None = None,
        on_progress: Callable[[StepProgress], None] | None = None,
    ) -> None:
        if not 0.01 <= poll_interval <= 10:
            raise ValueError("Poll interval must be between .01 and 10 seconds.")
        self.device = device
        self.workflows = dict(workflows or {})
        self.poll_interval = poll_interval
        self.on_step = on_step
        self.on_detection = on_detection
        self.on_progress = on_progress
        self._index = 0
        self.control = threading.Condition()
        self.paused = False
        self.pause_epoch = 0
        self.stopped = False
        self.running = False
        self.count = 0
        self.last_diagnostic: bytes | None = None

    def pause(self) -> None:
        with self.control:
            self.paused = True
            self.pause_epoch += 1
            self._forget_frame()
            self.control.notify_all()

    def resume(self) -> None:
        with self.control:
            self.paused = False
            self.control.notify_all()

    def stop(self) -> None:
        with self.control:
            self.stopped = True
            self.control.notify_all()

    def _forget_frame(self) -> None:
        """Make the device take a new screenshot for the next image check."""
        forget = getattr(self.device, "forget_frame", None)
        if callable(forget):
            forget()

    def _check(self, serial: str, deadline: float) -> None:
        with self.control:
            while self.paused and not self.stopped:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise WorkflowTimeout("Workflow timed out while paused.")
                self.control.wait(min(self.poll_interval, remaining))
            if self.stopped:
                raise WorkflowStopped("Workflow stopped by user.")
        if time.monotonic() >= deadline:
            raise WorkflowTimeout("Workflow timed out.")
        if not self.device.is_connected(serial):
            raise WorkflowError("Device disconnected.")

    def _wait(self, seconds: float, serial: str, deadline: float) -> None:
        self._forget_frame()
        end = min(time.monotonic() + seconds, deadline)
        while time.monotonic() < end:
            self._check(serial, deadline)
            with self.control:
                self.control.wait(
                    min(self.poll_interval, max(0, end - time.monotonic()))
                )
        self._check(serial, deadline)

    def _resolve(self, workflow: Workflow, active: set[str]) -> dict[str, Workflow]:
        """Return the workflow and every workflow it can call, keyed by ID."""
        if workflow.id in active:
            raise WorkflowError("Recursive workflow reference is not allowed.")
        active = active | {workflow.id}
        reachable = {workflow.id: workflow}

        def walk(steps):
            for step in steps:
                if not step.enabled:
                    continue
                if isinstance(step, RunWorkflow):
                    child = self.workflows.get(step.workflow)
                    if child is None or child.id != step.workflow:
                        raise WorkflowError(f"Workflow not found: {step.workflow}")
                    reachable.update(self._resolve(child, active))
                elif isinstance(step, (Loop, Retry)):
                    walk(step.steps)
                elif isinstance(step, Condition):
                    walk(step.then)
                    walk(step.otherwise)

        walk(workflow.steps)
        return reachable

    def _check_resolution(
        self, workflows: Mapping[str, Workflow], serial: str, deadline: float
    ) -> None:
        made_for = {
            key: tuple(value.resolution)
            for key, value in workflows.items()
            if value.resolution is not None
        }
        if not made_for:
            return
        self._check(serial, deadline)
        width, height = self.device.screen_size(serial)
        for key, size in made_for.items():
            if size != (width, height):
                raise WorkflowError(
                    f"Workflow {key} was made for {size[0]} × {size[1]}, but the "
                    f"device screen is {width} × {height}. Restore the device "
                    "resolution or build the workflow again for this one."
                )

    def run(self, workflow: Workflow, serial: str, *, dry_run: bool) -> None:
        if not isinstance(workflow, Workflow):
            raise TypeError("A validated Workflow is required.")
        if type(dry_run) is not bool:
            raise TypeError("dry_run must be a boolean.")
        if not serial or serial != serial.strip():
            raise WorkflowError("An explicitly selected device is required.")
        with self.control:
            if self.running:
                raise WorkflowError("This runner is already in use.")
            self.running = True
        restore_cancelled = False
        previous_cancelled = None
        if (
            hasattr(self.device, "cancelled")
            and getattr(self.device, "cancelled", None) is None
        ):
            previous_cancelled = self.device.cancelled
            self.device.cancelled = lambda: self.stopped
            restore_cancelled = True
        try:
            try:
                workflow = Workflow.model_validate(
                    workflow.model_dump(mode="json", warnings=False)
                )
                self.workflows = {
                    key: Workflow.model_validate(
                        value.model_dump(mode="json", warnings=False)
                    )
                    for key, value in self.workflows.items()
                }
            except (TypeError, ValueError, AttributeError) as exc:
                raise WorkflowError("Invalid workflow definition.") from exc
            if not any(step.enabled for step in workflow.steps):
                raise WorkflowError("Every step of this workflow is disabled.")
            reachable = self._resolve(workflow, set())
            with DeviceLocks().acquire(serial):
                self.count = 0
                self.last_diagnostic = None
                deadline = time.monotonic() + workflow.timeout
                try:
                    self._check_resolution(reachable, serial, deadline)
                    self._execute(
                        workflow.steps,
                        serial,
                        dry_run,
                        deadline,
                        workflow.max_steps,
                    )
                except WorkflowStopped:
                    raise
                except Exception:
                    capture = getattr(self.device, "capture_diagnostic", None)
                    if callable(capture):
                        try:
                            self.last_diagnostic = capture(serial)
                        except Exception:  # noqa: BLE001 - retain the original failure
                            logger.warning(
                                "Could not capture workflow diagnostic screenshot."
                            )
                    raise
        finally:
            log_times = getattr(self.device, "log_times", None)
            if callable(log_times):
                log_times()
            if restore_cancelled:
                self.device.cancelled = previous_cancelled
            with self.control:
                self.running = False
                self.stopped = False
                self.paused = False

    def _detect(
        self, serial: str, template: str, threshold: float, deadline: float, roi=None
    ):
        while True:
            self._check(serial, deadline)
            with self.control:
                epoch = self.pause_epoch
            result = self.device.detect(
                serial, template, threshold, tuple(roi) if roi is not None else None
            )
            self._check(serial, deadline)
            with self.control:
                if not self.paused and epoch == self.pause_epoch:
                    return result
                self._forget_frame()

    def _wait_for(
        self, serial: str, template: str, threshold: float, deadline: float, roi=None
    ) -> tuple[int, int]:
        while True:
            match = self._detect(serial, template, threshold, deadline, roi)
            if match is not None:
                return match
            self._wait(self.poll_interval, serial, deadline)

    @staticmethod
    def _raise_missed(exc: WorkflowError, deadline: float) -> None:
        """Raise the error of a wait, as a missed image if only its own time ended."""
        if isinstance(exc, WorkflowTimeout) and time.monotonic() < deadline:
            raise ImageNotFound(str(exc)) from exc
        raise exc

    def _look_for(
        self, step: Condition | Retry, serial: str, deadline: float
    ) -> tuple[int, int] | None:
        """Look for the image of a step until its own time ends."""
        give_up = time.monotonic() + step.timeout
        while True:
            match = self._detect(
                serial, step.template, step.threshold, deadline, step.roi
            )
            remaining = give_up - time.monotonic()
            if match is not None or remaining <= 0:
                return match
            # The last wait is shorter, so there is a check at the limit.
            self._wait(min(self.poll_interval, remaining), serial, deadline)

    def _retry(
        self, step: Retry, serial: str, deadline: float, limit: int, within
    ) -> None:
        """Run the steps of a retry until its image appears."""

        def appeared(match) -> bool:
            status = "not_found" if match is None else "found"
            self._report_detection(step, step.template, step.threshold, status, match)
            return match is not None

        if appeared(
            self._detect(serial, step.template, step.threshold, deadline, step.roi)
        ):
            return
        problem = ""
        for number in range(1, step.count + 1):
            around = (*within, (step, number))
            try:
                self._execute(step.steps, serial, False, deadline, limit, around)
                problem = ""
            except ImageNotFound as exc:
                problem = f" Last problem: {exc}"
                logger.info(
                    "Try %d of %d of step %s: %s", number, step.count, step.id, exc
                )
            self._report_progress(step, around)
            if appeared(self._look_for(step, serial, deadline)):
                return
        if step.on_failure == "stop":
            tries = "1 try" if step.count == 1 else f"{step.count} tries"
            raise ImageNotFound(
                f"{step.template} did not appear after {tries}.{problem}"
            )

    def _report_detection(
        self,
        step,
        template: str,
        threshold: float,
        status: str,
        center=None,
        *,
        role: str = "template",
    ) -> None:
        if self.on_detection:
            self.on_detection(
                DetectionEvent(
                    step.id,
                    step.action,
                    template,
                    status,
                    threshold,
                    self.count,
                    center,
                    role,
                )
            )

    def _send_unchecked(
        self, step: TapCenter | PressKey, serial: str, deadline: float
    ) -> None:
        """Send input that does not depend on what is on the screen."""
        if isinstance(step, TapCenter):
            width, height = self.device.screen_size(serial)
        while True:
            self._check(serial, deadline)
            with self.control:
                if self.paused:
                    continue
                if self.stopped:
                    raise WorkflowStopped("Workflow stopped by user.")
                if isinstance(step, TapCenter):
                    self.device.tap(serial, width // 2, height // 2)
                else:
                    self.device.press_key(serial, step.key)
                return

    def _report_progress(self, step, within) -> None:
        if self.on_progress:
            self.on_progress(StepProgress(self._index, step, within))

    def _execute(
        self,
        steps,
        serial: str,
        dry_run: bool,
        deadline: float,
        limit: int,
        within: tuple[tuple[WorkflowStep, int], ...] = (),
    ) -> None:
        for position, step in enumerate(steps):
            if not step.enabled:
                continue
            self._check(serial, deadline)
            self.count += 1
            if self.count > limit:
                raise WorkflowError("Maximum step limit reached.")
            if self.on_step:
                self.on_step(step.id, step.action, self.count)
            if not within:
                self._index = position
            self._report_progress(step, within)
            if isinstance(step, Stop):
                raise WorkflowStopped("Workflow stopped by stop step.")
            if isinstance(step, Wait):
                self._wait(step.seconds, serial, deadline)
            elif isinstance(step, WaitFor):
                for attempt in range(step.retry_limit + 1):
                    attempt_deadline = min(deadline, time.monotonic() + step.timeout)
                    try:
                        match = self._wait_for(
                            serial,
                            step.template,
                            step.threshold,
                            attempt_deadline,
                            step.roi,
                        )
                        self._report_detection(
                            step, step.template, step.threshold, "found", match
                        )
                        break
                    except WorkflowStopped:
                        raise
                    except WorkflowError as exc:
                        if (
                            time.monotonic() < attempt_deadline
                            or time.monotonic() >= deadline
                            or attempt == step.retry_limit
                        ):
                            if time.monotonic() >= attempt_deadline:
                                self._report_detection(
                                    step, step.template, step.threshold, "not_confirmed"
                                )
                            self._raise_missed(exc, deadline)
            elif isinstance(step, Detect):
                match = self._detect(
                    serial, step.template, step.threshold, deadline, step.roi
                )
                self._report_detection(
                    step,
                    step.template,
                    step.threshold,
                    "found" if match is not None else "not_found",
                    match,
                )
                if match is None:
                    raise ImageNotFound(f"Template not detected: {step.template}")
            elif isinstance(step, Condition):
                match = self._look_for(step, serial, deadline)
                found = match is not None
                self._report_detection(
                    step,
                    step.template,
                    step.threshold,
                    "found" if found else "not_found",
                    match,
                )
                branch = (*within, (step, int(found)))
                self._report_progress(step, branch)
                self._execute(
                    step.then if found else step.otherwise,
                    serial,
                    dry_run,
                    deadline,
                    limit,
                    branch,
                )
            elif isinstance(step, Loop):
                for number in range(1, step.count + 1):
                    self._execute(
                        step.steps,
                        serial,
                        dry_run,
                        deadline,
                        limit,
                        (*within, (step, number)),
                    )
            elif isinstance(step, Retry):
                if dry_run:  # nothing is tapped, so the image cannot appear
                    self._report_detection(
                        step, step.template, step.threshold, "skipped"
                    )
                    around = (*within, (step, 1))
                    self._execute(step.steps, serial, True, deadline, limit, around)
                else:
                    self._retry(step, serial, deadline, limit, within)
            elif isinstance(step, RunWorkflow):
                child = self.workflows[step.workflow]
                self._execute(
                    child.steps,
                    serial,
                    dry_run,
                    min(deadline, time.monotonic() + child.timeout),
                    min(limit, self.count + child.max_steps),
                    (*within, (step, 0)),
                )
            elif isinstance(step, (TapCenter, PressKey)):
                if not dry_run:
                    self._send_unchecked(step, serial, deadline)
            elif isinstance(step, (Tap, TapTemplate, Swipe)):
                give_up = time.monotonic() + getattr(step, "wait_limit", 0)
                while True:
                    self._check(serial, deadline)
                    with self.control:
                        epoch = self.pause_epoch
                    detect_pair = getattr(self.device, "detect_pair", None)
                    if isinstance(step, TapTemplate) and callable(detect_pair):
                        state, target = detect_pair(
                            serial,
                            step.expected_state,
                            0.8,
                            step.template,
                            step.threshold,
                            tuple(step.roi) if step.roi is not None else None,
                        )
                    elif (
                        isinstance(step, TapTemplate)
                        and step.expected_state == step.template
                        and step.roi is None
                        and step.threshold >= 0.8
                    ):
                        target = self._detect(
                            serial, step.template, step.threshold, deadline
                        )
                        if target is not None or step.threshold == 0.8:
                            state = target
                        else:
                            state = self._detect(
                                serial, step.expected_state, 0.8, deadline
                            )
                    else:
                        state = self._detect(serial, step.expected_state, 0.8, deadline)
                        target = (
                            self._detect(
                                serial,
                                step.template,
                                step.threshold,
                                deadline,
                                step.roi,
                            )
                            if isinstance(step, TapTemplate)
                            else None
                        )
                    ready = state is not None and (
                        target is not None or not isinstance(step, TapTemplate)
                    )
                    remaining = give_up - time.monotonic()
                    if not ready and remaining > 0:
                        # The last wait is shorter, so there is a check at the limit.
                        self._wait(min(self.poll_interval, remaining), serial, deadline)
                        continue
                    self._check(serial, deadline)
                    with self.control:
                        if self.paused or self.pause_epoch != epoch:
                            self._forget_frame()
                            continue
                        if self.stopped:
                            raise WorkflowStopped("Workflow stopped by user.")
                        self._report_detection(
                            step,
                            step.expected_state,
                            0.8,
                            "found" if state is not None else "not_found",
                            state,
                            role="required screen",
                        )
                        if state is None:
                            raise ImageNotFound(
                                f"Unexpected screen: {step.expected_state} not detected."
                            )
                        if isinstance(step, TapTemplate) and target is None:
                            self._report_detection(
                                step,
                                step.template,
                                step.threshold,
                                "not_found",
                                role="tap target",
                            )
                            raise ImageNotFound(
                                f"Template not detected: {step.template}"
                            )
                        if isinstance(step, TapTemplate):
                            self._report_detection(
                                step,
                                step.template,
                                step.threshold,
                                "found",
                                target,
                                role="tap target",
                            )
                        if not dry_run:
                            if isinstance(step, Tap):
                                self.device.tap(serial, step.x, step.y)
                            elif isinstance(step, TapTemplate):
                                self.device.tap(serial, *target)
                            else:
                                self.device.swipe(
                                    serial,
                                    step.x1,
                                    step.y1,
                                    step.x2,
                                    step.y2,
                                    step.duration_ms,
                                )
                    break
                if not dry_run and step.expected_next:
                    next_deadline = min(deadline, time.monotonic() + step.timeout)
                    try:
                        match = self._wait_for(
                            serial, step.expected_next, 0.8, next_deadline
                        )
                    except WorkflowStopped:
                        raise
                    except WorkflowError as exc:
                        if time.monotonic() >= next_deadline:
                            self._report_detection(
                                step,
                                step.expected_next,
                                0.8,
                                "not_confirmed",
                                role="expected next screen",
                            )
                        self._raise_missed(exc, deadline)
                    self._report_detection(
                        step,
                        step.expected_next,
                        0.8,
                        "found",
                        match,
                        role="expected next screen",
                    )
                elif dry_run and step.expected_next:
                    self._report_detection(
                        step,
                        step.expected_next,
                        0.8,
                        "skipped",
                        role="expected next screen",
                    )
