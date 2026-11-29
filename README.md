# Slime Automation

A local Windows desktop tool planned for automating daily quests in SLIME: ISEKAI Memories using BlueStacks, ADB, computer vision and configurable workflows.

The Devices page supports ADB discovery, connection, device details, and screenshots. The Templates page can test PNG image matching; automation is not implemented.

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

To test matching, capture a screenshot on Devices, open Templates, select one or more PNG files, and choose **Test matching**. The strongest match per template is shown when its score meets the threshold. Optionally enter all four ROI fields (X, Y, width, height) in screenshot pixels. Templates must fit within the ROI and contain visual detail. PNG alpha is ignored; transparent pixels are treated as colors. The screenshot stays in memory and is cleared if the selected device changes.

See `Overview.md` for requirements and `docs/architecture.md` for the current architecture.

---

© 2026 Namchok Singhachai. Slime Automation is released under the MIT License.
