# Slime Automation

A local Windows desktop tool planned for automating daily quests in SLIME: ISEKAI Memories using BlueStacks, ADB, computer vision and configurable workflows.

The current application is an early desktop shell. Its seven pages are placeholders; device connections and automation are not implemented.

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

See `Overview.md` for requirements and `docs/architecture.md` for the current architecture.
