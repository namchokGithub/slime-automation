# System context for improvements

Reviewed on 2026-12-03 against commit `7cafa09`. This is a source and documentation snapshot, not a certification of runtime behavior or real-game reliability. Recommendations below are proposed work, not implemented features or an approved implementation plan.

## Product and current boundary

Slime Automation is a local desktop application targeting Windows 11 and BlueStacks 5 for SLIME: ISEKAI Memories. It uses ADB and image matching without modifying game files or memory. Requirements and intended roadmap are in [Overview.md](../Overview.md).

The repository implements tools for preparing, editing, and observing workflows. The Dashboard runs dry runs only. Since 2026-12-03, Flow Builder builds workflows from screenshots and runs them live by user decision; no playable, verified Predator Battle workflow is provided. Predator observation files are read-only detection prototypes, not a complete quest sequence.

## Implemented components

| Area | Current implementation | Primary source |
| --- | --- | --- |
| Application | PySide6 Widgets, navigation, dark/light themes, structured logging | `src/slime_automation/app.py`, `src/slime_automation/ui/main_window.py` |
| Devices | ADB discovery, connection, device information, screenshots, explicit device targeting, subprocess timeouts | `src/slime_automation/adb/client.py`, `src/slime_automation/ui/pages/devices.py` |
| Vision | PNG loading, normalized template matching, ROI, optional multiscale search, match scores and coordinates | `src/slime_automation/vision/matching.py` |
| Templates | Import, crop, edit, save, compare, and delete local templates | `src/slime_automation/storage/templates.py`, `src/slime_automation/ui/pages/vision.py` |
| Workflow definitions | Strict Pydantic models, JSON schema, local CRUD, import/export, step forms and ordering | `src/slime_automation/engine/models.py`, `src/slime_automation/storage/workflows.py`, `src/slime_automation/ui/pages/workflows.py` |
| Execution | Guarded input, conditions, bounded loops, sub-workflows, timeout, pause/resume/stop, diagnostic capture | `src/slime_automation/engine/runner.py`, `src/slime_automation/engine/adapter.py` |
| Dashboard | Dry-run preflight, progress, detection events, controls, failure-image preview | `src/slime_automation/engine/dryrun.py`, `src/slime_automation/ui/pages/dashboard.py` |
| Teach Mode | Build template-based detect, wait-for, and guarded tap-template steps | `src/slime_automation/engine/teach.py`, `src/slime_automation/ui/pages/teach.py` |
| Retry observation | Classify available, exhausted, ambiguous, or unknown using one captured frame; no input | `src/slime_automation/engine/retry_observe.py`, `src/slime_automation/engine/retry_state.py` |
| Flow Builder | Screenshot normalization, box-to-step conversion, flow save, live Test step/Run/Stop | `src/slime_automation/engine/flow_builder.py`, `src/slime_automation/storage/flows.py`, `src/slime_automation/ui/pages/flow_builder.py` |
| Predator observations | Nine detection-only screen observations with a CLI entry point | `src/slime_automation/engine/observe.py`, `workflows/predator_observe/` |

Supported workflow actions are `tap`, `tap_template`, `swipe`, `wait`, `wait_for`, `detect`, `condition`, `loop`, `run_workflow`, and `stop`. See [workflows.md](workflows.md) and [predator-observe.md](predator-observe.md) for behavior and limitations.

## Architecture and local data

- `engine/` owns workflow definitions and execution independently of the GUI; a device adapter bridges execution to ADB and vision.
- `adb/`, `vision/`, `storage/`, and `ui/` provide separate infrastructure and presentation responsibilities. GUI device and detection work uses background workers and signals.
- Local settings, templates, workflows, and diagnostic screenshots live under `.slime-automation/` relative to the working directory and are ignored by Git. Launching from a different directory can select a different data location.
- `DeviceLocks` prevents concurrent engine ownership of the same serial within one process. It does not coordinate with external processes.
- Cancellation is cooperative. An active ADB command may continue until completion or timeout. Matching cancellation depends on the caller supplying the supported callback; the engine adapter currently does not supply it.
- Logs are bounded and held in memory, with manual export. Diagnostic screenshots saved on failure remain on disk until manually removed.

## Runtime requirements and inspection limits

`pyproject.toml` requires Python `>=3.15,<3.16`. Runtime dependencies are NumPy, OpenCV headless, Pydantic, and PySide6 Essentials; development tools are Pytest and Ruff. `uv.lock` records resolved versions. These declarations do not establish that the dependencies are installed on a particular machine. ADB and BlueStacks are external prerequisites; PyInstaller remains planned.

The inspected macOS environment exposed Python 3.13.3. No project `.venv` was found, and `uv`, `adb`, `ruff`, and `pytest` were not found on PATH. The inspected interpreter lacked PySide6, OpenCV, Pydantic, Pytest, and Ruff. No dependencies were installed during this review.

Read-only checks performed:

- Parsed all 10 repository workflow/schema JSON files successfully.
- Parsed `pyproject.toml` and `uv.lock` successfully.
- Python 3.13 parsed 60 of 62 Python files under `src/` and `tests/`. It rejected the unparenthesized multiple-exception syntax in `ui/pages/devices.py:128` and `ui/pages/settings.py:40`. This older-interpreter result does not establish a defect under the required Python 3.15 runtime.
- Application startup, automated tests, Ruff checks, packaging, ADB operations, and real-game behavior were not verified.

Existing tests cover ADB mocks, vision, models, execution, stores, UI pages, diagnostics, and retry behavior. Their presence is not evidence that they currently pass. Use targeted local checks in a compatible environment; do not substitute this snapshot for test results.

## Gaps and improvement candidates

### Real-game validation

Predator observations do not transition between screens. A verified sequence covering quest entry, team selection, Auto Battle, results, Retry, and completion remains missing. The documentation states that the source screenshots are not included. Retry markers and thresholds need validation against available, exhausted, unrelated, and visually ambiguous screens before they drive actions.

Unknown or ambiguous classification should remain a stopping condition for any future live flow. Existing image guards do not determine whether arbitrary coordinates would purchase items or refill resources; live GUI execution from Flow Builder is enabled by user decision, so the user is responsible for flows that could spend resources, and game-specific restrictions remain unverified.

### Threshold consistency

Template metadata stores thresholds, workflow detection steps carry their own thresholds, and the runner uses a fixed `0.80` for required/next-screen guards. Dashboard Retry checks also use `0.80`; the comparison tool's trial threshold does not update Dashboard or saved thresholds. Clarify which value controls each operation before changing behavior. A single global value may not suit all markers.

### Detection cost and frame consistency

`AdbVisionDevice.detect()` captures a screenshot and loads the template for each detection. Multiscale matching considers 50% through 200% in 2% increments, up to 76 candidate scales before size filtering. Measure capture, decode, load, and matching time before choosing an optimization.

Required-state and tap-target checks currently use separate detection calls and therefore separate screenshots. If future live execution needs both checks to describe one moment, evaluate shared-frame detection and freshness requirements. The read-only Retry check already compares all required markers on one frame. No timing or frame-consistency failure was reproduced in this review.

### Documentation drift

The README opening still says automation is not implemented, while later sections describe the engine and GUI dry runs. The architecture document also contains older statements about unavailable GUI workflow execution alongside descriptions of Dashboard execution. AGENTS.md omits newer Teach and Retry tools in its summary, and the Phase 0–1 plan is historical rather than a current completion record. Reconcile these descriptions in a separately approved documentation change; preserve all existing project policies.

## Suggested next sequence

1. Establish a compatible Python 3.15 environment and record targeted test/lint results for the components being improved.
2. Align current-state documentation around engine live capability, GUI dry-run limits, and unverified game workflows.
3. Collect labeled Predator screenshots, including negative examples, and evaluate marker thresholds and cross-matches.
4. Verify individual screen transitions and stopping rules before assembling a complete Predator workflow.
5. Profile detection and cancellation latency; optimize only measured bottlenecks while preserving state freshness.
6. Live GUI execution is available from Flow Builder (user decision, 2026-12-03); verify each flow, the Retry policy, and resource-spending behavior before relying on it unattended.

This sequence does not authorize code changes, dependency installation, new tests, or live device actions. Follow [AGENTS.md](../AGENTS.md) for scope approval and testing rules when selecting the next task.
