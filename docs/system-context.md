# System context for improvements

First reviewed on 2026-12-03 against commit `7cafa09`, and updated on 2026-12-24 against commit `8aa61a8`. This is a source and documentation snapshot, not a certification of runtime behavior or real-game reliability. Recommendations below are proposed work, not implemented features or an approved implementation plan.

## Product and current boundary

Slime Automation is a local desktop application targeting Windows 11 and BlueStacks 5 for SLIME: ISEKAI Memories. It uses ADB and image matching without modifying game files or memory. Requirements and intended roadmap are in [Overview.md](../Overview.md).

The repository implements tools for preparing, editing, and observing workflows. The Dashboard runs dry runs only. Since 2026-12-03, Flow Builder builds workflows from screenshots and runs them live by user decision; no playable, verified Predator Battle workflow is provided. Predator observation files are read-only detection prototypes, not a complete quest sequence.

## Implemented components

| Area | Current implementation | Primary source |
| --- | --- | --- |
| Application | PySide6 Widgets, frameless Fluent window, dark/light themes, InfoBar notifications, structured logging | `src/slime_automation/app.py`, `src/slime_automation/ui/main_window.py`, `src/slime_automation/ui/widgets/` |
| Devices | ADB discovery, connection, device information, screenshots, explicit device targeting, subprocess timeouts | `src/slime_automation/adb/client.py`, `src/slime_automation/ui/pages/devices.py` |
| Vision | PNG loading, normalized template matching, ROI, optional multiscale search, match scores and coordinates | `src/slime_automation/vision/matching.py` |
| Templates | Import, crop, edit, save, compare, and delete local templates | `src/slime_automation/storage/templates.py`, `src/slime_automation/ui/pages/vision.py` |
| Workflow definitions | Strict Pydantic models, JSON schema, local CRUD, import/export, step forms and ordering | `src/slime_automation/engine/models.py`, `src/slime_automation/storage/workflows.py`, `src/slime_automation/ui/pages/workflows.py` |
| Execution | Guarded input, conditions, bounded loops, sub-workflows, timeout, pause/resume/stop, diagnostic capture | `src/slime_automation/engine/runner.py`, `src/slime_automation/engine/adapter.py` |
| Dashboard | Dry-run preflight, progress, detection events, controls, failure-image preview | `src/slime_automation/engine/dryrun.py`, `src/slime_automation/ui/pages/dashboard.py` |
| Teach Mode | Build template-based detect, wait-for, and guarded tap-template steps | `src/slime_automation/engine/teach.py`, `src/slime_automation/ui/pages/teach.py` |
| Retry observation | Classify available, exhausted, ambiguous, or unknown using one captured frame; no input | `src/slime_automation/engine/retry_observe.py`, `src/slime_automation/engine/retry_state.py` |
| Retry comparison | Compare two retry templates across screenshots; experimental attempt count through Windows OCR | `src/slime_automation/vision/retry_comparison.py`, `src/slime_automation/vision/retry_count.py` |
| Screens and Buttons | Saved screenshots with named areas that any flow can use; recognition of new captures, usage lookup, delete protection, and position updates | `src/slime_automation/storage/screens.py`, `src/slime_automation/storage/buttons.py` |
| Flow Builder | Screenshot normalization, box-to-step conversion, waits, Wait for Image, if/else conditions, repeats, running other flows, reordering, flow save, rename, duplicate, delete, JSON editing, ZIP export and import with images, live Test step/Run/Stop | `src/slime_automation/engine/flow_builder.py`, `src/slime_automation/storage/flows.py`, `src/slime_automation/storage/bundles.py`, `src/slime_automation/ui/pages/flow_builder.py` |
| Predator observations | Nine detection-only screen observations with a CLI entry point | `src/slime_automation/engine/observe.py`, `workflows/predator_observe/` |

Supported workflow actions are `tap`, `tap_template`, `swipe`, `wait`, `wait_for`, `detect`, `condition`, `loop`, `run_workflow`, and `stop`. See [workflows.md](workflows.md) and [predator-observe.md](predator-observe.md) for behavior and limitations.

## Architecture and local data

- `engine/` owns workflow definitions and execution independently of the GUI; a device adapter bridges execution to ADB and vision.
- `adb/`, `vision/`, `storage/`, and `ui/` provide separate infrastructure and presentation responsibilities. GUI device and detection work uses background workers and signals.
- Local settings, templates, workflows, and diagnostic screenshots live under `.slime-automation/` relative to the working directory and are ignored by Git. Launching from a different directory can select a different data location.
- `DeviceLocks` prevents concurrent engine ownership of the same serial within one process. It does not coordinate with external processes.
- Cancellation is cooperative. An active ADB command may continue until completion or timeout. The runner supplies a cancellation callback to the engine adapter, which matching checks between scales.
- Logs are bounded and held in memory, with manual export. Diagnostic screenshots saved on failure remain on disk until manually removed.

## Runtime requirements and inspection limits

`pyproject.toml` requires Python `>=3.15,<3.16`. Runtime dependencies are NumPy, OpenCV headless, Pydantic, and PySide6 Essentials; development tools are Pytest and Ruff. `uv.lock` records resolved versions. These declarations do not establish that the dependencies are installed on a particular machine. ADB and BlueStacks are external prerequisites; PyInstaller remains planned.

Checks run on macOS with Python 3.15.2 on 2026-12-24:

- `uv run ruff check .` passed.
- `QT_QPA_PLATFORM=offscreen uv run pytest -q` passed all 262 tests.
- `docs/workflow.schema.json` matched the schema generated by `Workflow.model_json_schema()`.

These checks use fake devices. ADB was not installed on that machine. The Windows window behavior, Windows OCR, packaging, real ADB operations, and real-game behavior were not verified.

## Gaps and improvement candidates

### Real-game validation

Predator observations do not transition between screens. A verified sequence covering quest entry, team selection, Auto Battle, results, Retry, and completion remains missing. The documentation states that the source screenshots are not included. Retry markers and thresholds need validation against available, exhausted, unrelated, and visually ambiguous screens before they drive actions.

Unknown or ambiguous classification should remain a stopping condition for any future live flow. Existing image guards do not determine whether arbitrary coordinates would purchase items or refill resources; live GUI execution from Flow Builder is enabled by user decision, so the user is responsible for flows that could spend resources, and game-specific restrictions remain unverified.

### Threshold consistency

Template metadata stores thresholds, workflow detection steps carry their own thresholds, and the runner uses a fixed `0.80` for required/next-screen guards. Dashboard Retry checks also use `0.80`; the comparison tool's trial threshold does not update Dashboard or saved thresholds. Clarify which value controls each operation before changing behavior. A single global value may not suit all markers.

### Detection cost and frame consistency

`AdbVisionDevice.detect()` captures a screenshot for each detection. The adapter caches decoded templates, and matching tries the original size first and stops at the first size that meets the threshold. An image that is not on screen still costs the full search of up to 76 sizes, from 50% through 200% in 2% increments. Measure capture, decode, and matching time before choosing another optimization.

`tap_template` checks its required screen and tap target on one frame. A preceding `wait_for` and the `expected_next` check use separate frames. The screen can still change between the capture and the tap.

### Flow Builder limits

- Flows saved without a recorded `resolution` run unchecked. With multiscale search on, a coordinate step in such a flow can match its screen on a changed device resolution and tap the wrong position.
- Export JSON on the Workflows page does not include Screens, Buttons, or other images. **Edit Flow > Export** in Flow Builder does.
- A condition checks the screen once. A slow transition can select the Else branch, unless a **Wait for Image** step comes first.

### Documentation drift

The second half of `README.md`, after its Documentation section, repeats longer instructions that commit `4fce641` had removed and merge `e02a2df` restored. Decide whether to remove it or move it into `docs/`.

## Suggested next sequence

1. Run the app on Windows 11 with BlueStacks and record the results for the window, device, and Flow Builder features.
2. Resolve the Flow Builder limits and the repeated README section above.
3. Collect labeled Predator screenshots, including negative examples, and evaluate marker thresholds and cross-matches.
4. Verify individual screen transitions and stopping rules before assembling a complete Predator workflow.
5. Profile detection and cancellation latency; optimize only measured bottlenecks while preserving state freshness.
6. Live GUI execution is available from Flow Builder (user decision, 2026-12-03); verify each flow, the Retry policy, and resource-spending behavior before relying on it unattended.

This sequence does not authorize code changes, dependency installation, new tests, or live device actions. Follow [AGENTS.md](../AGENTS.md) for scope approval and testing rules when selecting the next task.
