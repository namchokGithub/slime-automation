# Slime Automation

A local Windows desktop tool planned for automating daily quests in SLIME: ISEKAI Memories using BlueStacks, ADB, computer vision and configurable workflows.

The Devices page supports ADB discovery, connection, device details, and screenshots. The Templates page can test PNG image matching. The Flow Builder page builds flows from screenshots and runs them live on the selected device; the Dashboard runs dry runs only.

## Setup

Requires Python 3.15 and uv. From the repository root, run `uv sync` to create the environment and install dependencies. PySide6 Essentials provides the Qt Widgets used by the shell.

On Windows, launch the application with:

```powershell
.\.venv\Scripts\python.exe -m slime_automation
```

Run focused local checks with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check .
```

On the Devices page, enter the path to `adb.exe` (or use `adb` when it is on PATH), enter the emulator host and port, and choose Connect or Discover. Select an online device to refresh its information or capture a screenshot. ADB and BlueStacks must be installed and configured separately; no device is connected automatically. ADB path, host, and port are saved in `.slime-automation/settings.json` under the current working directory when editing is finished. Run from the project root to reuse the same settings.

To test image matching, capture a screenshot on Devices, open Templates, select one or more PNG files, and choose **Test matching**. Each template's strongest match is shown when its score meets the threshold. Optionally enter all four ROI fields (X, Y, width, height) in screenshot pixels to restrict the search. Images must fit within the ROI and contain visual detail. Transparent PNG pixels are treated as ordinary colors; alpha masking is not supported. The screenshot is kept in memory and is cleared if the device selection changes.

To test matching, capture a screenshot on Devices, open Templates, select one or more PNG files, and choose **Test matching**. The strongest match per template is shown when its score meets the threshold. By default, the app searches sizes from 50% to 200% in 2% steps; disable multiple sizes to search the original size only. Multi-size matching may take several seconds per template. Optionally enter all four ROI fields (X, Y, width, height) in screenshot pixels. Templates must fit within the ROI and contain visual detail. PNG alpha is ignored; transparent pixels are treated as colors. The screenshot stays in memory and is cleared if the selected device changes.

To create a saved template, capture a screenshot, open Templates and choose **Crop screenshot**. Drag a rectangle over the target or enter pixel coordinates; use the zoom buttons, scrollbars or middle-mouse drag to navigate. Enter a name, optional category and threshold, then save. **Import PNG** opens the same editor for a local image. Select a saved item to preview, edit details, recrop, delete, or choose **Use for matching**. Saved images and metadata are stored under `.slime-automation/templates/` in the working directory, which is excluded from Git. Run from the project root to reuse them.

The Workflows page lists bundled examples and imported JSON, validates their structure, and imports or exports files. Imported files are stored in `.slime-automation/workflows/` under the working directory. Exports require a new filename and never overwrite an existing file. Validation does not check whether referenced templates or sub-workflows exist. The Dashboard can run a selected workflow in dry-run mode using the explicitly selected device; game input is never sent from the Dashboard. It shows progress and image checks (found, not found, not confirmed before timeout, or skipped), supports pause, resume and stop, and checks that referenced templates and sub-workflows exist before starting. Live execution through the GUI is available only from Flow Builder (see below). No playable game workflow is bundled or verified. See `docs/workflows.md` for its format and safety limitations.

Flow Builder lets you open a screenshot (PNG, JPG or BMP from any source) or capture the device screen, drag a box around what to tap, and add it as a step. Images are first normalized to the device resolution: equal sizes are used as is, images with the same shape are scaled, and others ask you to select the game area. Each tap step either finds the boxed image and taps it, or taps the box centre; both wait for the screen check before tapping and stop if it is not found. **Test selected step** and **Run flow** send real taps after a one-time confirmation per device and session; **Stop** ends the run after the current operation. You are responsible for flows that spend in-game resources.

The Workflows page can create, duplicate, edit JSON, add or edit steps with a form, arrange or remove steps, and delete local workflows after confirmation. The step form covers all engine actions, including condition branches and loop bodies. Built-in examples are read-only; duplicate them before editing. Teach Mode adds detect, wait-for, or guarded tap-template steps using saved templates; use Devices and Templates to capture and crop first. More complex steps can be edited in JSON.

Logs shows up to 1,000 in-memory messages with severity filtering and export. Dashboard shows the last 300 image-check results from the current run; detection events also appear in Logs. When a dry run fails, the app attempts to save a diagnostic screenshot under `.slime-automation/diagnostics/`. Dashboard and Logs can preview the current failure image, including its dimensions, last started step, failure reason, and saved location; a memory-only preview is available if saving fails. The screenshot is captured after the failure and may differ from the image used for matching. Remove saved files manually when no longer needed. Settings controls polling interval and multiscale search for new dry runs, plus defaults for new templates and taught-step timeouts. Settings and local data are relative to the working directory. Devices can save captured PNGs for the Templates comparison tool. The comparison tool accepts multiple selected templates and PNG screenshots and warns if multiple templates meet the threshold for one screenshot.

Settings also controls the default timeout for newly created steps and the default retry limit for new `wait_for` steps in Workflows and Teach Mode. A retry is an additional attempt after a timeout; zero means one attempt. Each attempt uses the step timeout, subject to the overall workflow timeout. Existing saved workflows retain their values, and defaults do not change steps already being edited. Older preferences use 30 seconds and zero retries when these settings are absent.

Choose **Dark** or **Light** under Settings → Theme and save to apply it. The choice is saved locally and restored on the next launch; Dark is the default.

The Dashboard also offers **Check retry state (read-only)**. It requires one selected online device and saved templates named `battle_result`, `retry_available`, and `retry_exhausted`. It checks all markers against one screenshot using threshold `0.80` and the multiscale setting. It reports available, exhausted, ambiguous, or unknown, and sends no game input. These templates and thresholds must be calibrated against real screenshots before they are used in any automated retry decision.

In Templates, **Compare retry states** compares two selected saved templates against the latest device screenshot and/or selected PNG screenshots. It displays both best scores and indicates when both match. Label examples as Available, Exhausted, or Other to check cross-matches and explore a threshold range; changing the trial threshold updates the results without matching again. The suggested range covers only the labeled examples and must be checked with additional images. This tool does not check `battle_result`, change saved thresholds, or apply its trial threshold to Dashboard. Dashboard remains fixed at `0.80`.

See `Overview.md` for requirements and `docs/architecture.md` for the current architecture.

![slimes](/src/assets/images/rimuru-128x128.png)

---

© 2026 Namchok Singhachai. Slime Automation is released under the MIT License.
