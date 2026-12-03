# Slime Automation

## Setup

Requires Windows, Python 3.15, uv, and separately configured BlueStacks and ADB. From the repository root:

```powershell
uv sync
.\.venv\Scripts\python.exe -m slime_automation
```

Run from the project root to reuse settings, templates, workflows, and diagnostics stored under `.slime-automation/`.

## Getting started

1. **Devices:** Set the ADB path and emulator host/port, choose **Connect** or **Discover**, then select an online device and capture a screenshot.
2. **Templates:** Choose **Crop screenshot** or **Import PNG** to save a template. Use **Test matching** to check its threshold and optional search region (ROI).
3. **Flow Builder:** Open or capture a screenshot, box the target, and add a tap step. **Test selected step** and **Run flow** send real taps after confirmation. Each step checks the screen before tapping; **Stop** ends the run after the current operation.

Use **Workflows** to create, edit, import, or export workflow JSON. **Teach Mode** adds template-based steps, **Logs** shows messages and failure screenshots, and **Settings** controls matching options, step defaults, and theme.

## Limitations

- **Dashboard** runs workflows in dry-run mode only and sends no game input. Live GUI execution is available through **Flow Builder**.
- No playable game workflow is bundled or verified. Review flows before running, especially steps that spend in-game resources.
- Image matching needs calibrated templates and thresholds. PNG alpha masking is unsupported; retry-state checks are read-only and require calibration against real screenshots.

## Development

Run local tests and lint checks on Windows:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check .
```

## Documentation

- [Requirements and roadmap](Overview.md)
- [Architecture](docs/architecture.md)
- [Workflow format and safety limitations](docs/workflows.md)

![slimes](/src/assets/images/rimuru-128x128.png)

---

© 2026 Namchok Singhachai. Released under the [MIT License](LICENSE).
