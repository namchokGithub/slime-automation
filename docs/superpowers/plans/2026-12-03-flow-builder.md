# Flow Builder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Flow Builder page where a user loads a screenshot, drags boxes to define tap steps, orders them, and runs the flow live on the selected device.

**Architecture:** A pure engine module converts "visual steps" to and from ordinary workflow step dicts. A storage module saves the flow through the existing `WorkflowStore` and `TemplateStore`. A new Qt page edits flows and runs them with the existing `WorkflowRunner(dry_run=False)` in a QThread. No changes to `engine/models.py` or `engine/runner.py`.

**Tech Stack:** Python 3.15, PySide6 Widgets, OpenCV, NumPy, Pydantic, Pytest, Ruff, uv.

**Spec:** `docs/superpowers/specs/2026-12-03-flow-builder-design.md`

## Global Constraints

- Do not modify `engine/models.py`, `engine/runner.py`, or the workflow JSON schema.
- The runner checks screens at a fixed `0.8`. The Flow Builder threshold range is `0.80`–`1.00`.
- Template and step references must match `^[A-Za-z0-9_-]{1,80}$`. The flow ID is limited to 1–64 characters of `[A-Za-z0-9_-]`, so `<flow_id>__sNN_<role>` fits in 80.
- Generated step IDs are `sNN_wait`, `sNN_tap`, and `sNN_delay`, where `NN` is a stable two-digit number (01–99) assigned when the visual step is created. It is not the list position.
- Template name: `<flow_id>__sNN_<role>`, where role is `target`, `check`, or `next`. Category = flow ID.
- Background work uses QThread and signals. Use pathlib, type hints, and `logging` (no `print`). Do not hardcode device addresses, resolutions, or paths.
- Local data lives under `Path.cwd() / ".slime-automation"`, as on the existing pages.
- AGENTS.md Git rule: **never run `git commit`**. Each task ends with a checkpoint (tests + Ruff), not a commit. The user commits.
- Commands on macOS: `QT_QPA_PLATFORM=offscreen uv run pytest -q <path>` and `uv run ruff check .`.

## Review Focus

1. Reordering steps must not rename templates or step IDs, because `NN` is stable. Test in Task 1.
2. A template name already used by a template outside the flow's category must block Save with a clear error, not cause a later "Multiple templates named" preflight failure. Test in Task 3.
3. A Workflow write that fails after templates were written must remove the templates created in that save. Test in Task 3.
4. Boxes smaller than 2 × 2 px, or that extend outside the image, must be rejected before a step is added. Test in Task 2.
5. Stopping or failing a Test step must still delete its temporary PNGs. Test in Task 5.

---

### Task 1: Visual step model and conversion (`engine/flow_builder.py`)

**Files:**
- Create: `src/slime_automation/engine/flow_builder.py`
- Test: `tests/test_flow_builder.py`

**Interfaces:**
- Produces:
  - `FLOW_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"`
  - `@dataclass class VisualStep: number: int; kind: Literal["tap_image", "tap_point", "wait"]; timeout: float = 30.0; threshold: float = 0.8; seconds: float = 1.0; point: tuple[int, int] | None = None; has_check: bool = False; has_next: bool = False`
    - For `tap_image`, `has_check=False` means the screen check uses the target template.
    - For `tap_point`, a check template is always required (`has_check` is ignored and treated as True).
  - `@dataclass class LockedStep: data: dict` (any step not produced by Flow Builder, kept verbatim)
  - `@dataclass class FlowDraft: flow_id: str; name: str; timeout: float = 600.0; items: list[VisualStep | LockedStep]`
  - `template_name(flow_id: str, number: int, role: Literal["target", "check", "next"]) -> str`
  - `required_templates(draft: FlowDraft) -> set[str]`: names that `draft` references from visual steps
  - `next_number(draft: FlowDraft) -> int`: max existing `NN` + 1; raises `ValueError` above 99
  - `box_center(x: int, y: int, w: int, h: int) -> tuple[int, int]`: `(x + w // 2, y + h // 2)`
  - `to_workflow_data(draft: FlowDraft) -> dict`: validated with `Workflow.model_validate`; raises `ValueError` on invalid input
  - `from_workflow(workflow: Workflow) -> FlowDraft`

Mapping, per spec "What one visual step becomes":

| kind | generated steps |
| --- | --- |
| `tap_image` | `wait_for(id=sNN_wait, template=T, timeout, threshold)`, then `tap_template(id=sNN_tap, template=T, threshold, expected_state=C or T, expected_next=N?, timeout)` |
| `tap_point` | `wait_for(id=sNN_wait, template=C, timeout, threshold=0.8)`, then `tap(id=sNN_tap, x, y, expected_state=C, expected_next=N?, timeout)` |
| `wait` | `wait(id=sNN_delay, seconds)` |

In the table, T, C and N are `template_name(flow_id, NN, "target" | "check" | "next")`.

`from_workflow` recognizes a group only when the IDs and shapes match the table exactly, with consecutive `sNN_wait` + `sNN_tap` sharing the same NN. A top-level step that does not match becomes a `LockedStep` in place. Steps nested in `loop` or `condition` stay inside their locked parent.

- [ ] **Step 1: Write the failing tests** in `tests/test_flow_builder.py`:
  - `test_tap_image_round_trip`: a draft with one `tap_image` (NN=1, flow `daily`) → `to_workflow_data` gives ids `["s01_wait", "s01_tap"]`, `steps[1]["template"] == "daily__s01_target"`, `steps[1]["expected_state"] == "daily__s01_target"`. `from_workflow(Workflow.model_validate(data))` equals the original draft.
  - `test_tap_point_uses_check_template`: `point=(640, 360)` → `steps[1] == {... "action": "tap", "x": 640, "y": 360, "expected_state": "daily__s01_check"}` and `steps[0]["template"] == "daily__s01_check"`.
  - `test_wait_step`: `seconds=2.5` → `{"id": "s03_delay", "action": "wait", "seconds": 2.5}`.
  - `test_reorder_keeps_ids`: items with numbers 1, 2 reordered to 2, 1 → ids `["s02_wait", "s02_tap", "s01_wait", "s01_tap"]`.
  - `test_locked_steps_preserved`: a workflow with a `loop` step and a `detect` between two builder groups → `from_workflow` yields `[VisualStep, LockedStep, LockedStep, VisualStep]`, and `to_workflow_data` reproduces the original step list exactly.
  - `test_threshold_below_point_eight_rejected`: `threshold=0.79` → `ValueError`.
  - `test_flow_id_pattern`: a 65-character ID or `"a b"` → `ValueError`. A 64-character ID's longest template name is ≤ 80.
  - `test_next_number`: numbers {1, 4} → 5. Number 99 present → `ValueError`.
  - `test_required_templates`: a `tap_image` with `has_next` plus a `tap_point` → `{"f__s01_target", "f__s01_next", "f__s02_check"}`.
- [ ] **Step 2: Run** `QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_flow_builder.py`. Expected: FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** the interfaces above in `src/slime_automation/engine/flow_builder.py`. No Qt or storage imports.
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Checkpoint.** Run `uv run ruff check .` and the full suite; both clean. No commit.

---

### Task 2: Image normalization (`vision/resize.py` + math in `engine/flow_builder.py`)

**Files:**
- Create: `src/slime_automation/vision/resize.py`
- Modify: `src/slime_automation/engine/flow_builder.py`
- Test: `tests/test_image_normalize.py`

**Interfaces:**
- Produces (engine, pure):
  - `normalization_mode(image_size: tuple[int, int], target: tuple[int, int]) -> Literal["same", "scale", "crop"]`
    - `"same"` when the sizes are equal.
    - `"scale"` when `abs(iw/ih - tw/th) / (tw/th) <= 0.01`.
    - Otherwise `"crop"`.
  - `lock_aspect(rect: tuple[int, int, int, int], target: tuple[int, int], bounds: tuple[int, int]) -> tuple[int, int, int, int]`: shrinks the rect's width or height around its top-left corner to match the target ratio, then clamps it to the bounds.
  - `validate_box(rect: tuple[int, int, int, int], bounds: tuple[int, int]) -> None`: `ValueError` if `w < 2`, `h < 2`, or the rect extends outside the bounds.
- Produces (vision):
  - `decode_image(data: bytes) -> NDArray[np.uint8]`: any format `cv2.imdecode` reads (PNG, JPG, BMP); raises `MatchError` on failure.
  - `is_lossy(data: bytes) -> bool`: True for JPEG magic `b"\xff\xd8\xff"`.
  - `resize_to(image: NDArray, size: tuple[int, int]) -> NDArray`: `cv2.INTER_AREA` when shrinking both axes, else `cv2.INTER_CUBIC`.
  - `crop(image: NDArray, rect: tuple[int, int, int, int]) -> NDArray`
  - `encode_png(image: NDArray) -> bytes`: the result must pass `decode_png`.

- [ ] **Step 1: Write the failing tests:**
  - `test_mode_same_scale_crop`:
    - `(1280, 720)` vs `(1280, 720)` → `"same"`
    - `(1920, 1080)` vs `(1280, 720)` → `"scale"`
    - `(1296, 759)` vs `(1280, 720)` → `"crop"`
  - `test_lock_aspect`: `(10, 10, 400, 400)` with target `(1280, 720)` and bounds `(1296, 759)` → `w / h` within 1% of `16 / 9`.
  - `test_validate_box`: `(0, 0, 1, 5)` → `ValueError`; `(1270, 0, 20, 20)` in `(1280, 720)` → `ValueError`; `(0, 0, 2, 2)` → passes.
  - `test_resize_and_encode`: a 1920×1080 array → `resize_to` gives `shape == (720, 1280, 3)`. `decode_png(encode_png(x)).shape` equals `x.shape`.
  - `test_decode_jpeg_and_lossy`: JPEG bytes from `cv2.imencode(".jpg", ...)` decode correctly; `is_lossy` is True for them and False for PNG.
- [ ] **Step 2: Run** `QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_image_normalize.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the interfaces.
- [ ] **Step 4: Run** the same command. Expected: pass.
- [ ] **Step 5: Checkpoint.** Ruff and the full suite clean. No commit.

---

### Task 3: Save flows and temporary templates (`storage/flows.py`) + target resolution setting

**Files:**
- Create: `src/slime_automation/storage/flows.py`
- Modify: `src/slime_automation/ui/pages/settings.py` (add two functions only; no UI change)
- Test: `tests/test_flow_store.py`

**Interfaces:**
- Consumes: Task 1 `FlowDraft`, `to_workflow_data`, and `required_templates`; `TemplateStore.list/create/replace_image/delete`; `WorkflowStore.create/update`. Read `storage/templates.py` for the exact delete signature.
- Produces:
  - `class FlowSaveError(ValueError)`
  - `save_flow(draft: FlowDraft, images: dict[str, bytes], workflows: WorkflowStore, templates: TemplateStore, path: Path | None = None, expected: bytes | None = None) -> WorkflowEntry`
    - `images` maps a template name to PNG bytes for new or replaced crops only.
    - Order:
      1. Validate the draft with `to_workflow_data`.
      2. Every name in `required_templates` must exist either in `images` or as a template with category == flow ID. Otherwise raise `FlowSaveError("Missing image for <name>")`.
      3. Any template with that name in a *different* category raises `FlowSaveError("Template name <name> is used outside this flow")`.
      4. Write the images: `replace_image` if the name exists in the flow's category, otherwise `create(name, category=flow_id, threshold=step threshold)`.
      5. Call `workflows.create` (when `path is None`) or `workflows.update(path, data, expected)`. On failure, delete the templates created in step 4, then raise `FlowSaveError`.
      6. Delete category-`flow_id` templates that are not in `required_templates`.
  - `write_temp_templates(images: dict[str, bytes], directory: Path) -> dict[str, Path]`: writes `<uuid>.png` per name.
  - `remove_temp_templates(paths: dict[str, Path]) -> None`: unlinks the files, ignoring `OSError`.
- Produces (settings.py):
  - `read_target_resolution(path: Path) -> tuple[int, int] | None`: key `"target_resolution": [w, h]`, each value an int in 1–10000; anything invalid returns None.
  - `write_target_resolution(path: Path, size: tuple[int, int]) -> None`: merges into the existing JSON, using the same atomic temp-file pattern as `SettingsPage.save`.

- [ ] **Step 1: Write the failing tests** (use `tmp_path`, with real `TemplateStore` and `WorkflowStore`):
  - `test_save_new_flow_writes_templates_and_workflow`: one `tap_image` plus its image → one template named `f__s01_target`, category `f`; the workflow file validates.
  - `test_resave_removes_unreferenced_templates`: save with steps 1 and 2, remove step 2, save again with `path`/`expected` → only the `f__s01_*` templates remain. A manual template with category `other` is untouched.
  - `test_name_used_outside_flow_blocks_save`: a pre-existing template named `f__s01_target` with category `manual` → `FlowSaveError`; no workflow is written.
  - `test_missing_image_blocks_save` → `FlowSaveError`.
  - `test_workflow_failure_rolls_back_new_templates`: a duplicate workflow ID → `FlowSaveError`, and `templates.list()` is unchanged.
  - `test_temp_templates_cleanup`: the written paths exist; after `remove_temp_templates` none exist.
  - `test_target_resolution_round_trip`: write `(1280, 720)` → read gives `(1280, 720)`; the other keys in the file are preserved. Invalid JSON or `[0, 5]` → None.
- [ ] **Step 2: Run** `QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_flow_store.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** Log each save and cleanup with `logging.getLogger("slime_automation.flows")`.
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Checkpoint.** Ruff and the full suite clean. No commit.

---

### Task 4: Flow Builder page — image, boxes, step list, save (`ui/pages/flow_builder.py`)

**Files:**
- Create: `src/slime_automation/ui/pages/flow_builder.py`
- Create: `src/slime_automation/ui/dialogs/normalize_image.py`
- Test: `tests/test_flow_builder_page.py`

**Interfaces:**
- Consumes: Tasks 1–3; `CropView` from `ui/dialogs/template_editor.py` (reuse it, do not copy it); `devices.device_list.currentData()`, `devices.adb_path.text()`, `devices.busy`; `AdbClient(path).resolution(serial)` and `.screenshot(serial)` (call them in a QThread worker, as `DevicesPage` does).
- Produces:
  - `class FlowBuilderPage(QWidget)` with:
    - signals `running_changed = Signal(bool)` and `idle = Signal()`
    - property `busy: bool`
    - method `cancel() -> None`
    - constructor `__init__(self, devices, workflows: WorkflowStore | None = None, templates: TemplateStore | None = None, *, settings_path: Path | None = None, adapter_factory=None, preferences=None, diagnostics_directory: Path | None = None, confirm_live=None)`
    - `confirm_live: Callable[[str], bool]`: the default shows a `QMessageBox` saying "This sends real taps to <serial>. Continue?" with a "Don't ask again this session" checkbox. Tests inject a lambda.
  - Testable methods, so tests do not need mouse events:
    - `load_image_bytes(data: bytes) -> None`
    - `set_box(role: str, rect: tuple[int, int, int, int]) -> None`
    - `add_step() -> None` and `update_step() -> None`
    - `add_wait(seconds: float) -> None`
    - `move_step(index: int, delta: int) -> None` and `delete_step(index: int) -> None`
    - `new_flow(flow_id: str, name: str) -> None`
    - `open_flow(path: Path) -> None`
    - `save() -> bool`
  - `class NormalizeImageDialog(QDialog)`: shows the image in `CropView`, enforces `lock_aspect` on the selection, and returns a crop rect.

Behavior (spec "Page layout", "Source images", "Templates", "Editing existing flows"):
- Normalization on load:
  - Target resolution comes from the selected device. Otherwise use `read_target_resolution`, or ask with two spin boxes. Store it with `write_target_resolution`.
  - `"same"`: use the image as it is.
  - `"scale"`: `resize_to` the target and show a notice.
  - `"crop"`: open `NormalizeImageDialog`, then crop and `resize_to`.
  - If `is_lossy`, show the notice "JPG images may match less reliably".
  - Capture skips normalization.
- The mode radio buttons (By image / By coordinate) and the screen-check choice (same box / draw another box) set which role the next drag assigns: `target`, `check`, or `next`.
- `add_step` validates the boxes with `validate_box`, crops them with `crop` + `encode_png`, keeps the bytes in `self.pending_images[name]`, and appends a `VisualStep` with `next_number`. For `tap_point`, `point = box_center(box)`.
- The step list shows a thumbnail (the pending crop, or the saved template image), a label, and locked rows in grey with the text "(kept as is)".
- The header has a flow timeout spin box (1–3600 s, default 600) that maps to `FlowDraft.timeout`.
- The flow selector lists only non-builtin `WorkflowStore` entries. The flow ID is read-only after `new_flow`.
- `save()` calls `save_flow` with `path` and `expected` (the file bytes read on open). On success it clears `pending_images`; on error it shows the message in the status label.

- [ ] **Step 1: Write the failing tests** (offscreen Qt; the `DevicePage` fake as in `tests/test_dashboard.py`; images from `cv2.imencode(".png", np.zeros(...))`):
  - `test_add_tap_image_step_and_save`: set the target resolution to 1280×720, load a 1280×720 image, `new_flow("daily", "Daily")`, `set_box("target", (100, 100, 40, 30))`, `add_step`, `save()` → True. Workflow ids are `["s01_wait", "s01_tap"]`, and the template `daily__s01_target` exists with size 40×30.
  - `test_tap_point_centre`: box `(100, 100, 41, 31)` → the saved `tap` has `x == 120`, `y == 115`.
  - `test_scale_on_load`: a 1920×1080 image with target 1280×720 → the page image is 1280×720 and the status mentions scaling.
  - `test_crop_required_on_mismatched_aspect`: a 1296×759 image with the dialog patched to return `(8, 31, 1280, 720)` → the page image is 1280×720.
  - `test_reject_tiny_box`: box `(0, 0, 1, 1)` → `add_step` adds nothing, and the status shows an error.
  - `test_reorder_and_delete`: three steps, `move_step(2, -1)`, `delete_step(0)` → save gives the ids in the expected order with stable NN.
  - `test_locked_steps_survive_edit`: open a workflow containing a `loop`, add a step, save → the `loop` is still present and unchanged.
  - `test_jpg_notice`: loading JPEG bytes → the status contains "JPG".
- [ ] **Step 2: Run** `QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_flow_builder_page.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the page and the dialog.
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Checkpoint.** Ruff and the full suite clean. No commit.

---

### Task 5: Live Run, Test step, Stop (same page)

**Files:**
- Modify: `src/slime_automation/ui/pages/flow_builder.py`
- Test: `tests/test_flow_builder_run.py`

**Interfaces:**
- Consumes:
  - `WorkflowRunner`, `WorkflowStopped`, `DetectionEvent` (`engine/runner.py`)
  - `prepare_dry_run(root, flows, templates) -> (paths, children)` (`engine/dryrun.py`)
  - `AdbVisionDevice(AdbClient(path), paths, multi_scale=...)`
  - `DiagnosticRecord`, `DiagnosticViewer`
  - `write_temp_templates` and `remove_temp_templates` (Task 3)
- Produces:
  - `class FlowRunWorker(QThread)`: signals `progress(str, str, int)`, `outcome(str, str)`, `diagnostic(bytes, str, str)`. Constructor `(adapter, workflow, serial, children, parent=None, *, poll_interval=0.25, cleanup: Callable[[], None] | None = None)`. `run()` calls `runner.run(..., dry_run=False)` and always calls `cleanup` in `finally`.
  - Page methods `run_flow() -> None`, `test_step(index: int) -> None`, `stop() -> None`.

Behavior (spec "Running"):
- **`run_flow`:**
  1. If there are unsaved changes, call `save()` first, and abort if it fails.
  2. Run the same preflight as `DashboardPage.start`: unique workflow IDs, then `prepare_dry_run`, then build the adapter from `preferences()`.
  3. Call `confirm_live(serial)` unless already confirmed this session.
  4. Start the worker.
- **`test_step(index)`:**
  1. Build `Workflow(id=f"{flow_id}__test", name="Test step", steps=<that item's generated steps>, timeout=draft.timeout)`.
  2. Template paths = saved paths for names in `templates.list()`, merged with `write_temp_templates(pending images for that step, .slime-automation/tmp)`.
  3. Set `cleanup` to remove those temp files.
  4. Test step is disabled for `LockedStep` rows.
- **While running:** disable the editing controls, call `devices.setEnabled(False)`, emit `running_changed(True)`, and show the current step and elapsed time in the status bar.
- **Refuse to start:** when `devices.busy`, or when an `is_other_busy()` callable (constructor kwarg, default `lambda: False`) returns True.
- **On finish:** re-enable the controls and emit `running_changed(False)` and `idle`.
- **On failure:** save the diagnostic exactly as `DashboardPage._save_diagnostic` does, and enable the "View failure image" button.
- **Logging:** use `logging.getLogger("slime_automation.flow_builder")` for start, stop, and outcome.

- [ ] **Step 1: Write the failing tests.** Use a recording fake adapter: `detect` returns `(5, 5)`, `tap` appends to a list, `is_connected` returns True. Wait for the worker with `worker.wait(5000)` and `app.processEvents()`.
  - `test_run_flow_sends_live_taps`: one `tap_image` step → `taps == [(serial, 5, 5)]`, and the outcome is `"completed"`.
  - `test_run_requires_confirmation`: `confirm_live` returns False → no worker starts and `taps == []`.
  - `test_confirmation_asked_once_per_session`: two runs → `confirm_live` is called once.
  - `test_test_step_runs_only_that_step`: three steps, `test_step(1)` → only the second step's tap is recorded.
  - `test_test_step_unsaved_uses_temp_and_cleans_up`: an unsaved step → after completion no files remain in `tmp`, and `templates.list()` is unchanged.
  - `test_test_step_cleanup_on_failure`: the adapter's `detect` returns None → the outcome is `"failed"` and the temp files are removed.
  - `test_stop`: the adapter's `detect` sleeps 0.2 s; call `stop()` right after `run_flow` → the outcome is `"stopped"`.
  - `test_unexpected_screen_no_tap`: `detect` returns None for the check template → the outcome is `"failed"`, the message contains "not detected", and `taps == []`.
- [ ] **Step 2: Run** `QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_flow_builder_run.py`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Checkpoint.** Ruff and the full suite clean. No commit.

---

### Task 6: Wire into the main window and update docs

**Files:**
- Modify: `src/slime_automation/ui/main_window.py`
- Modify: `tests/test_shell.py` (navigation count 7 → 8)
- Modify: `README.md`, `AGENTS.md` (Project Summary → Current state only), `Overview.md` (the line at ~311 about verifying before enabling automatic execution), `docs/architecture.md`, `docs/system-context.md`, `docs/workflows.md`

**Interfaces:**
- Consumes: `FlowBuilderPage` (Tasks 4–5).

Changes:
- `PAGES`: insert `("Flow Builder", "Flow builder", "Build and run flows from screenshots.")` after `"Workflows"`. Construct `FlowBuilderPage(self.devices_page, settings_path=self.settings_page.path, preferences=lambda: read_preferences(self.settings_page.path), is_other_busy=lambda: self.dashboard_page.busy)`.
- Connect `flow_builder_page.running_changed` so that `dashboard_page.start_button.setEnabled(not running)`.
- Connect `flow_builder_page.idle` to `_finish_close`. Add `flow_builder_page.busy` and `.cancel()` to `closeEvent` and `_finish_close`.
- Sidebar note: change `"Local · Dry-run mode"` to `"Local · Live runs from Flow Builder"`.
- Docs:
  - State that live GUI execution is available from Flow Builder (user decision A, 2026-12-03).
  - State that the screen check before every tap remains mandatory.
  - State that the user is responsible for flows that spend in-game resources.
  - Dashboard remains dry-run only.
  - `docs/workflows.md` gets a short Flow Builder section covering step mapping, template naming, normalization, and Test step.
  - Preserve all existing policies in AGENTS.md.

- [ ] **Step 1: Update `tests/test_shell.py`** to expect 8 navigation items, including "Flow Builder" after "Workflows". Add `test_flow_builder_running_disables_dashboard_start`: emit `running_changed(True)` → `dashboard_page.start_button.isEnabled()` is False.
- [ ] **Step 2: Run** `QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_shell.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the wiring, then edit the docs.
- [ ] **Step 4: Run** the full suite and `uv run ruff check .`. Expected: all pass, Ruff clean.
- [ ] **Step 5: Final checkpoint.** Run `git status` and `git diff --stat`, then hand the Windows test checklist from the spec to the user. No commit; suggest a commit message instead.
