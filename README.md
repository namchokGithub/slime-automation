# Slime Automation

A local Windows desktop tool planned for automating daily quests in SLIME: ISEKAI Memories using BlueStacks, ADB, computer vision and configurable workflows.

The Devices page supports ADB discovery, connection, device details, and screenshots. Other pages remain placeholders; automation is not implemented.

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

On the Devices page, enter the path to `adb.exe` (or use `adb` when it is on PATH), enter the emulator host and port, and choose Connect or Discover. Select an online device to refresh its information or capture a screenshot. ADB and BlueStacks must be installed and configured separately; no device is connected automatically.

See `Overview.md` for requirements and `docs/architecture.md` for the current architecture.
