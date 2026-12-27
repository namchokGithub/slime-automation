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
2. **Build Flow**. Open or capture a screenshot, add a step with **+ Step**, then draw around a game button and save the flow. Settings change the selected step at once, and **Undo** (Ctrl+Z) reverses a change. Right-click a step and choose **Disable** to skip it without deleting it. Reuse saved Screens and Buttons, copy steps by right-clicking one and choosing **Duplicate** or from other flows with **+ Step > From another flow…**, tap the screen center, press an Android key, and add waits, repeats, retries until an image appears, conditions with Then and Else branches, or steps that run another flow. The **⋯** menu renames, duplicates, combines, deletes, imports, and exports flows; an exported ZIP file includes the images. Run also has **Import** and **Export** for saved flows.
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
- [Building flows, workflow format, and safety limitations](docs/workflows.md)
- [Tools guide: Library, dry runs, logs, and settings](docs/tools.md)

![slimes](/src/assets/images/rimuru-128x128.png)

---

© 2026 Namchok Singhachai. Released under the [MIT License](LICENSE).
