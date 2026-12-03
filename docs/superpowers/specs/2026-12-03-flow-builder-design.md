# Flow Builder — design (phase 1)

Date: 2026-12-03. Status: draft for approval.

## Intent

The user already knows the in-game steps and already has screenshots. They want to load an image, drag a box around the spot to tap, arrange those steps into a flow, and run it on BlueStacks. Today one step needs five pages (Devices → Templates → Teach → Workflows → Dashboard), each tap needs two separately cropped templates, and the GUI can only dry-run. Previous agent sessions kept collecting screenshots instead of building this tool.

Success: on Windows, the user builds a 3–5 step flow from their own screenshots in one page, tests a single step, runs the whole flow live, and can stop it at any time.

## Goals

- One new navigation page, **Flow Builder**, for creating, editing, testing, and running a flow.
- Load an existing image file (PNG/JPG) or capture the selected device's screen.
- Drag a box on the image to define a step; templates are cropped and saved automatically.
- Per-step tap mode (user decision "C"): **by image** (default) or **by coordinate** (centre of the box).
- Step list: reorder, delete, edit settings; add a Wait step.
- **Test step** (live, one step) and **Run** (live, whole flow) with **Stop**, against the device selected on Devices.

## Non-goals (phase 1)

- Per-step `delay_after`, `on_fail` (skip/retry), loop-until, unlimited loops, intervals, scheduling — phase 2.
- Building `condition`, `loop`, `run_workflow`, `swipe` in Flow Builder. Flows that already contain them still run; Flow Builder shows them as read-only rows (see Editing existing flows).
- Global hotkeys, PyInstaller packaging, Predator-specific content.
- Changes to the workflow JSON schema or `engine/models.py`.

## Anti-goals

- Tapping when the expected screen is not detected. The existing guard stays mandatory.
- A second execution engine or file format.
- Breaking existing pages, workflows, templates, or the 159 existing tests.

## Constraints

- Target Windows 11 + BlueStacks 5; developed on macOS. The user tests on Windows. macOS checks: `uv run pytest -q` (with `QT_QPA_PLATFORM=offscreen`) and `uv run ruff check .`.
- Follow AGENTS.md: GUI-independent engine, QThread workers + signals, pathlib, structured logging, no hardcoded paths/resolutions, explicit device.
- Template matching requires screenshots at the emulator's native resolution, without window chrome or DPI scaling.
- Runner facts this design relies on (`engine/runner.py`):
  - `tap_template` and `tap` detect the required screen (`expected_state`, fixed threshold 0.8) once and fail immediately if it is absent — they do not wait.
  - `wait_for` polls until the template appears or its timeout expires.
  - `expected_next` is waited for after a live tap, using the step's `timeout`.

## Approaches considered

1. **New Flow Builder page on the existing engine (chosen).** Writes normal workflow JSON and normal templates, runs with `WorkflowRunner(dry_run=False)`. Keeps all guards, diagnostics and tests; other pages keep working. Cost: a substantial new UI page.
2. Extend Teach and enable live runs in Dashboard. Less code, but still multi-page; does not fix the core complaint. Rejected.
3. Separate simple flow format and runner. Most UI freedom, but duplicates the engine and its safety guards. Rejected.

## Design

### Page layout

```
+-------------------------------------------------------------------+
| Flow: [Daily quest v] [New] [Save]   Device: emulator-5554        |
+-----------------------------+-------------------------------------+
| Steps                       |  Image  [Open image] [Capture]      |
|  1 [thumb] Tap "start"      |  +-------------------------------+  |
|  2 [thumb] Wait 2.0 s       |  |   screenshot, drag a box      |  |
|  3 [thumb] Tap @ (640,360)  |  |      [=== box ===]            |  |
|  [Up][Down][Delete]         |  +-------------------------------+  |
|  [+ Wait]                   |  Mode (o) By image ( ) By coordinate|
|                             |  Timeout [30] s  Threshold [0.80]   |
|                             |  Screen check: (o) same box         |
|                             |                ( ) draw another box |
|                             |  Next screen (optional): [draw box] |
|                             |  [Add step] / [Update step]         |
+-----------------------------+-------------------------------------+
| [Test step] [Run] [Stop]   Status: step 2/3 · running · 00:12     |
+-------------------------------------------------------------------+
```

The image view reuses `CropView` from `ui/dialogs/template_editor.py`. It maps view coordinates to image pixels via `mapToScene`, so Windows DPI scaling does not affect the stored box. Zoom and pan behave as in the template editor.

### What one visual step becomes

Each step in the Flow Builder list corresponds to one or more workflow steps. Generated IDs use the pattern `s<NN>_<role>`, e.g. `s03_wait`, `s03_tap`.

**By image** (default):
1. `wait_for` on the target template with the step timeout, so the flow waits for the button to appear (the runner's tap does not wait).
2. `tap_template` on the target template, `expected_state` = the screen-check template (default: the target template itself), optional `expected_next`.

**By coordinate:**
1. `wait_for` on the screen-check template.
2. `tap` at the centre of the box (integer pixels), `expected_state` = the screen-check template, optional `expected_next`.

A coordinate step must have a screen-check template. If the tap spot has no stable image (e.g. "tap anywhere to continue"), the user draws a second box on a stable part of the screen.

**Wait:** a `wait` step with seconds (0.1–3600).

### Threshold

The runner checks `expected_state` and `expected_next` at a fixed `0.8`, and `tap` has no threshold field. The per-step Threshold control therefore has a range of 0.80–1.00. It applies to the `wait_for` step and the `tap_template` target. *(Builder's call: avoids engine changes. A lower threshold would pass `wait_for` and then fail the 0.8 screen check on the same template.)*

### Templates

- Each box is cropped from the source image and saved through `TemplateStore.create`, using a PNG, the step threshold, and category = flow ID.
- Name: `<flow_id>__s<NN>_<role>`, where role is `target`, `check`, or `next`. Names stay unique, so `prepare_dry_run` preflight succeeds.
- Templates are written only when the user presses Save. Unsaved crops stay in memory.
- When a step is deleted, or a box is replaced, the flow's now-unreferenced templates are deleted on Save. Templates whose category does not equal the flow ID are never touched.

### Source images

- Phase 1 does not persist the full source screenshot. The step list shows the cropped thumbnail. To change a box, the user opens or captures an image again and presses **Update step**. *(Builder's call: keeps storage and schema unchanged.)*
- The user's screenshots come from several sources, and their sizes may not match the device (user answer). Every loaded image is therefore **normalized to the device resolution** before any box can be drawn:
  1. Target resolution = `adb.resolution(serial)` of the selected device. If no device is selected, the user enters width × height. The last value used is remembered in Settings; there is no hardcoded default.
  2. If the image already matches, nothing else happens.
  3. If its aspect ratio matches within 1%, the image is scaled to the target with area interpolation for downscaling and cubic for upscaling, and a notice is shown.
  4. Otherwise (window chrome, borders, a phone photo), the user drags a box around the game area first. The crop's aspect ratio is locked to the target. The crop is then scaled to the target.
- JPG and other lossy inputs are accepted, with a notice that match scores may be lower.
- **Capture** from the device always yields a native-resolution image and skips normalization.
- Normalization happens only in memory. The user's original files are never modified.

### Editing existing flows

- The flow selector lists editable (non-builtin) workflows. A step group is recognized as editable when its IDs match the `sNN_*` pattern above; every other step is shown as a locked row and kept unchanged on Save.
- Save uses `WorkflowStore.create` for new flows and `WorkflowStore.update(path, data, expected)` for existing ones, so the store's conflict check is preserved.
- The flow ID is entered on New and is then read-only (it is part of template names).

### Running

- **Run** saves first (or refuses when there are unsaved, invalid changes). It then follows the same preflight as Dashboard (`prepare_dry_run`, unique workflow IDs, adapter from Settings preferences) and starts a QThread worker that calls `WorkflowRunner.run(workflow, serial, dry_run=False)`.
- **Test step** builds a temporary in-memory `Workflow` holding only that visual step's generated steps, and runs it live the same way. Test step also works on unsaved steps. It writes that step's crops as temporary PNGs under `.slime-automation/tmp/`, passes them to the adapter's name-to-path map, and deletes them when the test ends. It never writes through `TemplateStore` and never saves the flow. *(Builder's call.)*
- **Live-input confirmation:** the first live run or test in each app session shows a confirmation dialog ("This sends real taps to <serial>"). The user can tick "don't ask again this session".
- **Stop** calls `runner.stop()`. Stopping is cooperative: a running ADB command may finish first. The status bar shows the current step, elapsed time, and the outcome. A failure shows the diagnostic screenshot button, reusing `DiagnosticViewer`.
- While running, the Flow Builder editing controls, the Devices page, and the Dashboard Start button are disabled. The cross-page guard uses the same `busy` pattern the Dashboard uses with Devices.
- The workflow `timeout` (default 600 s, editable in the page header) bounds every run.

### Code placement

- `engine/flow_builder.py`: pure functions (no Qt) that convert a list of visual steps to and from workflow step dicts, generate IDs and names, and compute coordinate centres. Fully unit-tested.
- `ui/pages/flow_builder.py`: the page, workers, and dialogs.
- `ui/main_window.py`: adds the navigation entry after Workflows.
- `engine/flow_builder.py` also holds the normalization math (target size, aspect check, crop rect to scale). Pixel resizing uses OpenCV in a small function under `vision/`.
- Docs: `docs/workflows.md` gets a Flow Builder section. The user approved enabling live GUI execution now (decision "A"). README, AGENTS.md (current state), `Overview.md` (the "verify before enabling automatic execution" line), `docs/architecture.md`, and `docs/system-context.md` are updated to say this. They also state that the user is responsible for flows that spend resources, and that the screen guard remains mandatory.

### Tests

- Unit tests for `engine/flow_builder.py`: mapping both ways, ID and name generation, locked-step preservation, model validation.
- Page tests in the existing style (`tests/test_*_page.py`, offscreen Qt, fake adapter): add a step from a box, reorder, save, run with a fake adapter records taps, Stop.
- The existing suite must still pass.

## Left to the builder

- Widget-level layout details, icons, and exact wording.
- Worker class structure. Sharing a base class with `DryRunWorker` is optional.
- The thumbnail rendering approach.

## Windows test checklist (for the user)

1. `uv sync`, then `.venv\Scripts\python.exe -m pytest -q`.
2. Launch the app, select the BlueStacks device, and open Flow Builder.
3. Open screenshots from different sources (BlueStacks camera, Snipping Tool with window frame, a JPG). Confirm each one is scaled or asks for a game-area crop. Then drag a box around a button and add the step (by image).
4. Add a coordinate step and a Wait step, reorder them, and save.
5. With the game on the right screen, run Test step on one step; confirm the tap happens.
6. Run the whole flow, then run it again and press Stop midway.
7. Run on the wrong screen and confirm it stops with "Unexpected screen" and no tap.
