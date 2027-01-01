# System context for improvements

First reviewed on 2026-12-03 against commit `7cafa09`, and updated on 2026-12-27 against commit `8da151a`. This is a source and documentation snapshot, not a certification of runtime behavior or real-game reliability. Recommendations below are proposed work, not implemented features or an approved implementation plan.

## Product and current boundary

Slime Automation is a local desktop application targeting Windows 11 and BlueStacks 5 for SLIME: ISEKAI Memories. It uses ADB and image matching without modifying game files or memory. Requirements and intended roadmap are in [Overview.md](../Overview.md).

The repository implements tools for preparing, editing, running, and observing workflows. Build Flow builds flows from screenshots, and Run and Build Flow run them live by user decision (2026-12-03). The Dry run & retry check page never sends input. No playable, verified Predator Battle workflow is provided. Predator observation files are read-only detection prototypes, not a complete quest sequence.

## Implemented components

| Area | Current implementation | Primary source |
| --- | --- | --- |
| Application | PySide6 Widgets, frameless Fluent window, dark/light themes, InfoBar notifications, structured logging | `src/slime_automation/app.py`, `src/slime_automation/ui/main_window.py`, `src/slime_automation/ui/widgets/` |
| Devices | ADB discovery, connection, device information, screenshots, explicit device targeting, subprocess timeouts | `src/slime_automation/adb/client.py`, `src/slime_automation/ui/pages/devices.py` |
| Vision | PNG loading, normalized template matching, ROI, optional multiscale search that looks in a smaller copy first, match scores and coordinates | `src/slime_automation/vision/matching.py` |
| Library | List Screens, Buttons, and other images with the flows that use them; import, crop, edit, compare, and delete images | `src/slime_automation/storage/templates.py`, `src/slime_automation/ui/pages/vision.py` |
| Workflow definitions | Strict Pydantic models, JSON schema, local storage, step forms and ordering | `src/slime_automation/engine/models.py`, `src/slime_automation/storage/workflows.py`, `src/slime_automation/ui/dialogs/step_editor.py` |
| Execution | Guarded input, conditions and taps that wait for their image, bounded loops and retries, sub-workflows, disabled steps, progress reports, timeout, pause/resume/stop, diagnostic capture | `src/slime_automation/engine/runner.py`, `src/slime_automation/engine/adapter.py` |
| Run | Search saved flows, run and stop them live, state and time of each step, failure image, import and export | `src/slime_automation/ui/pages/run.py`, `src/slime_automation/ui/widgets/flow_list.py`, `src/slime_automation/ui/widgets/run_steps.py` |
| Dry run & retry check | Dry-run preflight, progress, detection events, controls, failure-image preview | `src/slime_automation/engine/dryrun.py`, `src/slime_automation/ui/pages/dashboard.py` |
| Retry observation | Classify available, exhausted, ambiguous, or unknown using one captured frame; no input | `src/slime_automation/engine/retry_observe.py`, `src/slime_automation/engine/retry_state.py` |
| Retry comparison | Compare two retry templates across screenshots; experimental attempt count through Windows OCR | `src/slime_automation/vision/retry_comparison.py`, `src/slime_automation/vision/retry_count.py` |
| Screens and Buttons | Saved screenshots with named areas that any flow can use; recognition of new captures, usage lookup, delete protection, and position updates | `src/slime_automation/storage/screens.py`, `src/slime_automation/storage/buttons.py` |
| Build Flow | Screenshot normalization, box-to-step conversion, waits, Wait for Image, center tap, key press, if/else conditions, repeats, retries until an image appears, running other flows; direct editing of main and nested steps, undo, reordering, duplicate, disable, copying steps from other flows; flow save, rename, duplicate, combine, delete, JSON editing, ZIP export and import with images; Test step, Dry run, Run, and Stop | `src/slime_automation/engine/flow_builder.py`, `src/slime_automation/storage/flows.py`, `src/slime_automation/storage/bundles.py`, `src/slime_automation/ui/pages/flow_builder.py` |
| Predator observations | Nine detection-only screen observations with a CLI entry point | `src/slime_automation/engine/observe.py`, `workflows/predator_observe/` |

Supported workflow actions are `tap`, `tap_template`, `swipe`, `tap_center`, `press_key`, `wait`, `wait_for`, `detect`, `condition`, `loop`, `retry`, `run_workflow`, and `stop`. See [workflows.md](workflows.md) and [predator-observe.md](predator-observe.md) for behavior and limitations.

## Architecture and local data

- `engine/` owns workflow definitions and execution independently of the GUI; a device adapter bridges execution to ADB and vision.
- `adb/`, `vision/`, `storage/`, and `ui/` provide separate infrastructure and presentation responsibilities. GUI device and detection work uses background workers and signals.
- Local settings, templates, workflows, and diagnostic screenshots live under `.slime-automation/` relative to the working directory and are ignored by Git. Launching from a different directory can select a different data location.
- `DeviceLocks` prevents concurrent engine ownership of the same serial within one process. It does not coordinate with external processes.
- Cancellation is cooperative. An active ADB command may continue until completion or timeout. The runner supplies a cancellation callback to the engine adapter, which matching checks between scales.
- Logs are bounded and held in memory, with manual export. Diagnostic screenshots saved on failure remain on disk until manually removed.

## Runtime requirements and inspection limits

`pyproject.toml` requires Python `>=3.15,<3.16`. Runtime dependencies are NumPy, OpenCV headless, Pydantic, and PySide6 Essentials; development tools are Pytest and Ruff. `uv.lock` records resolved versions. These declarations do not establish that the dependencies are installed on a particular machine. ADB and BlueStacks are external prerequisites; PyInstaller remains planned.

Checks run on macOS with Python 3.15.2 on 2026-12-27:

- `uv run ruff check .` passed.
- `QT_QPA_PLATFORM=offscreen uv run pytest -q` passed all 628 tests, run in five parallel parts.
- `docs/workflow.schema.json` matched the schema generated by `Workflow.model_json_schema()`.

These checks use fake devices. ADB was not installed on that machine.

The user tests on Windows 11 with BlueStacks. On 2026-12-24 they reported that these work:

- Creating Screens and Buttons, reusing, moving, and protecting them, and stopping when the device resolution differs.
- Choosing actions and targets from lists, Then and Else rows in the step list, and running older flows.
- Running flows that they built.

No Windows result is recorded for work after that date, including condition and nested tap waits, Combine flows, the Retry step, and the faster image search. Whether BlueStacks shortcuts react to **Press Key** is unknown. Windows OCR, packaging, and a complete quest are not verified.

## Gaps and improvement candidates

### Real-game validation

Predator observations do not transition between screens. A verified sequence covering quest entry, team selection, Auto Battle, results, Retry, and completion remains missing. The documentation states that the source screenshots are not included. Retry markers and thresholds need validation against available, exhausted, unrelated, and visually ambiguous screens before they drive actions.

Unknown or ambiguous classification should remain a stopping condition for any future live flow. Existing image guards do not determine whether arbitrary coordinates would purchase items or refill resources; live GUI execution is enabled by user decision, so the user is responsible for flows that could spend resources, and game-specific restrictions remain unverified.

### Threshold consistency

Template metadata stores thresholds, workflow detection steps carry their own thresholds, and the runner uses a fixed `0.80` for required/next-screen guards. The retry check also uses `0.80`; the comparison tool's trial threshold does not update the retry check or saved thresholds. Clarify which value controls each operation before changing behavior. A single global value may not suit all markers.

### Detection cost and frame consistency

`AdbVisionDevice.detect()` captures a screenshot for each detection. Matching tries the original size first and stops at the first size that meets the threshold. Other sizes are searched in a smaller copy first, and likely places are checked at full size. A device that answered less than a second ago is not asked again whether it is connected. A screenshot on which an image was found also serves the next check for up to 0.5 seconds, so a tap usually needs one screenshot instead of two. See [architecture.md](architecture.md).

One search of a full screen for an image that is not there, over all 76 sizes, took this long on a Mac with generated images. The times leave out ADB and PNG decoding.

| Screen | Full search | Current search |
| --- | --- | --- |
| 1280×720 | 1,222 ms | 155 ms |
| 1920×1080 | 2,795 ms | 260 ms |

Times on Windows are not known yet. The `Image checks` line in **Tools > Logs** reports them after each run. If the screenshot takes the most time, consider a capture without PNG compression.

`tap_template` checks its required screen and tap target on one frame. A frame on which a preceding `wait_for` or `expected_next` check found its image is used again for up to 0.5 seconds. The screen can still change between the capture and the tap. A tap now follows sooner after its image appears, so a game that ignores input during a transition can need a **Wait** step before it.

### Build Flow limits

- Flows saved without a recorded `resolution` run unchecked. With multiscale search on, a coordinate step in such a flow can match its screen on a changed device resolution and tap the wrong position.
- A condition selects the Else branch when its image does not appear within its **Wait up to** time. Conditions saved by older versions have no such time and check the screen once, so a slow transition can select Else.
- A tap inside Then, Else, or a repeat stops the run when its target does not appear within its **Wait up to** time, unless a **Retry** step is around it. Taps saved by older versions have no such time and check the screen once.

## Suggested next sequence

1. Try the work after 2026-12-24 on Windows 11 with BlueStacks: condition and nested tap waits, Combine flows, Retry, and stopping when the device is lost.
2. Collect the `Image checks` times from Windows, and optimize only what they show to be slow.
3. Build one complete, short quest flow that spends no in-game resources. Run it repeatedly and record where and why it stops.
4. Collect labeled Predator screenshots, including negative examples, and evaluate marker thresholds and cross-matches.
5. Verify individual screen transitions, the Retry policy, and stopping rules before running a complete Predator flow unattended.
6. Package the app with PyInstaller after a real flow runs reliably.

This sequence does not authorize code changes, dependency installation, new tests, or live device actions. Follow [AGENTS.md](../AGENTS.md) for scope approval and testing rules when selecting the next task.
