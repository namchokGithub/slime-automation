# Slime Automation

## Setup

Requires Windows, Python 3.15, uv, and separately configured BlueStacks and ADB. From the repository root:

```powershell
uv sync
.\.venv\Scripts\python.exe -m slime_automation
```

Run from the project root to reuse settings, templates, workflows, and diagnostics stored under `.slime-automation/`.

## Getting started

1. **Connect**. Open BlueStacks, choose **Find devices**, and select an online device. Use **Advanced connection** to enter an ADB path, host, or port. **Device tools & screenshot** provides capture and export.
2. **Build Flow**. Open or capture a screenshot, add a step with **+ Step**, then draw around a game button and save the flow. Settings change the selected step at once, and **Undo** (Ctrl+Z) reverses a change. Right-click a step and choose **Disable** to skip it without deleting it. Reuse saved Screens and Buttons, copy steps by right-clicking one and choosing **Duplicate** or from other flows with **+ Step > From another flow…**, tap the screen center, press an Android key, and add waits, repeats, conditions with Then and Else branches, or steps that run another flow. The **⋯** menu renames, duplicates, deletes, imports, and exports flows; an exported ZIP file includes the images. Run also has **Import** and **Export** for saved flows.
3. **Run**. Choose a saved flow, verify the selected device, and click **Run flow**. The first live run per device in a session asks for confirmation. Follow the current step and result in **Run activity**. **Stop run** requests a stop after the current operation.

Open **Tools** for dry runs, retry checks, the Library, logs, and settings.

## Limitations

- **Tools → Dry run & retry check** inspects workflows and retry state without sending game input.
- No playable game workflow is bundled or verified. Review flows before running, especially steps that spend in-game resources.
- Image matching needs calibrated templates and thresholds. PNG alpha masking is unsupported; retry-state checks are read-only and require calibration against real screenshots.

## Development

Run local tests and lint checks on Windows:

```powershell
.\.venv\Scripts\python.exe -m pytest -q --tb=short --basetemp="$env:TEMP\slime-pytest"
.\.venv\Scripts\ruff.exe check .
```

### For MacOS (Testing)

```Shell
uv run python -m slime_automation
```

## Documentation

- [Requirements and roadmap](Overview.md)
- [Architecture](docs/architecture.md)
- [Workflow format and safety limitations](docs/workflows.md)

To test matching, capture a screenshot on Connect, open **Tools → Library**, select one or more PNG files, and choose **Test matching**. The strongest match per template is shown when its score meets the threshold. By default, the app searches sizes from 50% to 200% in 2% steps; disable multiple sizes to search the original size only. Multi-size matching may take several seconds per template. Optionally enter all four ROI fields (X, Y, width, height) in screenshot pixels. Templates must fit within the ROI and contain visual detail. PNG alpha is ignored; transparent pixels are treated as colors. The screenshot stays in memory and is cleared if the selected device changes.

To create a saved template, capture a screenshot, open Library and choose **Crop screenshot**. Drag a rectangle over the target or enter pixel coordinates; use the zoom buttons, scrollbars or middle-mouse drag to navigate. Enter a name, optional category and threshold, then save. **Import PNG** opens the same editor for a local image. Select a saved item to see its preview and the flows that use it, edit details, recrop, delete, or choose **Use for matching**. An image that a saved flow uses cannot be renamed or deleted. Screens and Buttons are also listed; change them in Build Flow. Saved images and metadata are stored under `.slime-automation/templates/` in the working directory, which is excluded from Git. Run from the project root to reuse them.

Flows are stored in `.slime-automation/workflows/` under the working directory. Use the **⋯** menu beside **New flow** in Build Flow to rename, duplicate, delete, import, export, or edit the JSON of a flow. The **Dry run & retry check** tool tests a selected workflow using the explicitly selected device without sending game input. It shows progress and image checks (found, not found, not confirmed before timeout, or skipped), supports pause, resume and stop, and checks that referenced templates and sub-workflows exist before starting. Run executes saved local flows. Build Flow can also run or dry run the current flow, or test a selected step. See `docs/workflows.md` for its format and safety limitations.

Logs shows up to 1,000 in-memory messages with severity filtering and export. Dry run & retry check shows the last 300 image-check results from the current run; detection events also appear in Logs. When a dry run fails, the app attempts to save a diagnostic screenshot under `.slime-automation/diagnostics/`. Dry run & retry check and Logs can preview the current failure image, including its dimensions, last started step, failure reason, and saved location; a memory-only preview is available if saving fails. The screenshot is captured after the failure and may differ from the image used for matching. Remove saved files manually when no longer needed. Settings controls polling interval and multiscale search for new dry runs, plus defaults for new images. Settings and local data are relative to the working directory. Connect can save captured PNGs for the comparison tool in Library. The comparison tool accepts multiple selected templates and PNG screenshots and warns if multiple templates meet the threshold for one screenshot.

Settings also controls the default timeout and the default `wait_for` retry limit for steps added in the step editor for Then, Else, and Repeat. A retry is an additional attempt after a timeout; zero means one attempt. Each attempt uses the step timeout, subject to the overall workflow timeout. Existing saved workflows retain their values, and defaults do not change steps already being edited. Older preferences use 30 seconds and zero retries when these settings are absent.

Choose **Dark** or **Light** under Settings → Theme and save to apply it. The choice is saved locally and restored on the next launch; Dark is the default.

The dry run tool also offers **Check retry state (read-only)**. It requires one selected online device and saved templates named `battle_result`, `retry_available`, and `retry_exhausted`. It checks all markers against one screenshot using threshold `0.80` and the multiscale setting. It reports available, exhausted, ambiguous, or unknown, and sends no game input. These templates and thresholds must be calibrated against real screenshots before they are used in any automated retry decision.

In Library, **Compare retry states** compares two selected saved templates against the latest device screenshot and/or selected PNG screenshots. It displays both best scores and indicates when both match. Label examples as Available, Exhausted, or Other to check cross-matches and explore a threshold range; changing the trial threshold updates the results without matching again. The suggested range covers only the labeled examples and must be checked with additional images. This tool does not check `battle_result`, change saved thresholds, or apply its trial threshold to Dashboard. The retry check uses a fixed threshold of `0.80`.

The retry comparison searches 20%–200% when multiple sizes are enabled, which can help with smaller screenshot files. The similarity scores do not read the remaining-attempt count; a shared `Left: x` template can also match when no attempts remain.
The comparison also attempts to read the count with Windows OCR using the selected available template as the `Left: x` label anchor. The OCR result is experimental and must be checked against the screenshot; unreadable counts are shown as such. It requires Windows English OCR support. It does not change the retry check or control the game.

See `Overview.md` for requirements and `docs/architecture.md` for the current architecture.
![slimes](/src/assets/images/rimuru-128x128.png)

---

© 2026 Namchok Singhachai. Released under the [MIT License](LICENSE).
