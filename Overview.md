# Project: Slime Automation

## Role

Act as a senior Python software engineer specializing in desktop applications, computer vision, and Android automation.

Help me build a lightweight, maintainable Windows desktop application for automating repetitive daily quests in SLIME: ISEKAI Memories running on BlueStacks.

## 1. Project Objectives

Build a desktop application that can:

- Connect to BlueStacks through Android Debug Bridge (ADB).
- Capture Android screenshots without capturing the Windows desktop.
- Recognize game screens and UI elements using OpenCV template matching.
- Execute predefined, configurable workflows.
- Support sequential steps, conditional branching, loops, and waiting conditions.
- Automate daily quests without interfering with the user's mouse and keyboard.
- Allow users to create image templates and workflows through a graphical interface.
- Operate entirely locally without cloud services or external AI APIs.

The initial target is daily quest automation, specifically Predator Battle and Beatdown Battle.

## 2. Technology Stack

- Language: Python 3.15
- Desktop GUI: PySide6 (Qt Widgets)
- UI Styling: Qt Style Sheets (QSS)
- Computer Vision: OpenCV
- Image Processing: NumPy
- Android Communication: ADB
- Configuration Validation: Pydantic
- Configuration and Workflow Storage: JSON
- Package Management: uv
- Testing: Pytest
- Linting and Formatting: Ruff
- Distribution: PyInstaller (future phase)
- Target OS: Windows 11
- Target Emulator: BlueStacks 5

Prefer built-in Python and Qt capabilities before introducing additional dependencies.

## 3. Architecture Principles

- Keep the core automation engine independent of the GUI.
- Separate ADB communication, computer vision, workflow execution, and presentation layers.
- Use composition and clear module boundaries.
- Avoid unnecessary abstractions and premature optimization.
- Use type hints for public functions and important data structures.
- Use pathlib for filesystem operations.
- Use structured logging instead of print statements.
- Keep application settings and workflow definitions configurable.
- Never hardcode device addresses, screen resolutions, or machine-specific paths.
- Validate workflow definitions before execution.
- Ensure the application remains responsive during background operations.
- Use QThread workers and Qt Signals & Slots for communication between background tasks and the GUI.
- Implement cooperative cancellation for long-running operations.
- Apply timeouts to all external ADB commands.
- Avoid busy loops and unnecessary screenshot polling.
- Do not modify game files, read game memory, manipulate network traffic, or bypass anti-cheat mechanisms.

## 4. Target Project Structure

Create directories only when they are needed.

```text
slime-automation/
├── src/
│   └── slime_automation/
│       ├── __init__.py
│       ├── __main__.py
│       ├── app.py
│       ├── adb/
│       ├── vision/
│       ├── engine/
│       ├── actions/
│       ├── models/
│       ├── storage/
│       ├── config/
│       ├── workers/
│       ├── recorder/
│       └── ui/
│           ├── main_window.py
│           ├── pages/
│           ├── widgets/
│           ├── dialogs/
│           └── themes/
├── assets/
│   ├── icons/
│   └── templates/
├── workflows/
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/
├── docs/
├── .gitignore
├── .python-version
├── pyproject.toml
├── uv.lock
├── AGENTS.md
└── README.md
```

## 5. Desktop UI Requirements

Create a modern, lightweight desktop interface using PySide6.

### Design Direction

- Modern desktop utility application.
- Dark theme by default.
- Clean and minimal visual appearance.
- Consistent spacing, typography, and component styling.
- Sidebar-based navigation.
- Clear visual hierarchy.
- Responsive and resizable window layouts.
- Avoid excessive animations, gradients, and decorative effects.
- Use native window decorations initially.
- Do not use WebView, Electron, or web-based frontend frameworks.

### Main Navigation

1. Dashboard
2. Devices
3. Workflows
4. Templates
5. Teach Mode
6. Logs
7. Settings

### Dashboard

- Device connection status.
- Automation execution status.
- Available daily quest workflows.
- Workflow selection.
- Current execution step.
- Completed battle count.
- Execution duration.
- Start, Pause, Resume, and Stop controls.
- Recent activity logs.

### Devices

- Discover connected ADB devices.
- Connect and disconnect using a configurable host and port.
- Display device information and screen resolution.
- Capture and preview screenshots.
- Refresh device information.
- Display meaningful connection errors.

### Templates

- Capture screenshots from the selected device.
- Import existing PNG images.
- Select and crop screenshot regions.
- Zoom and pan within screenshots.
- Name and categorize templates.
- Preview saved templates.
- Configure matching thresholds.
- Test template matching against screenshots.
- Display detected bounding boxes and match scores.
- Edit and delete templates.

### Workflows

- Create, edit, duplicate, and delete workflows.
- Add, edit, remove, and reorder steps.
- Configure step parameters.
- Support conditional branches and bounded loops.
- Import and export workflow JSON.
- Validate workflows before execution.
- Test individual steps.
- Display execution progress.

### Teach Mode

- Capture the current game screen.
- Allow the user to select a target UI element.
- Save the selected region as an image template.
- Associate the template with an action.
- Add the action to a workflow.
- Configure waiting conditions and timeouts.
- Allow users to manually define the expected next game state.

Teach Mode is a rule-based workflow creation tool, not machine learning.

### Logs

- Real-time execution logs.
- Timestamp and severity levels.
- Filter by severity.
- Clear and export logs.
- Automatically capture diagnostic screenshots when execution fails.

### Settings

- ADB executable path.
- Default device host and port.
- Screenshot polling interval.
- Default template matching threshold.
- Default action timeout.
- Battle timeout.
- Maximum retry count.
- Theme preferences.
- Local storage location.

## 6. Core Automation Engine

### ADB Client

Support:

- Device discovery.
- Device connection and disconnection.
- Device-specific command execution.
- Screenshot capture.
- Tap actions.
- Swipe actions.
- Screen resolution detection.
- Connection health checks.
- Command timeout and error handling.

Always target the explicitly selected device.

### Vision Engine

Use OpenCV template matching as the initial recognition method.

Support:

- PNG template loading.
- Configurable matching thresholds.
- Region of Interest (ROI).
- Bounding box detection.
- Match score reporting.
- Template center coordinate calculation.
- Multiple templates for the same game state.
- Detection against captured screenshots.

Use screenshots captured directly from ADB.

Do not introduce machine learning or OCR during the initial implementation.

### Workflow Engine

Support the following action types:

- `tap`
- `tap_template`
- `swipe`
- `wait`
- `wait_for`
- `detect`
- `condition`
- `loop`
- `run_workflow`
- `stop`

Each workflow step should support relevant configuration such as:

- Unique step ID.
- Human-readable name.
- Action type.
- Template reference.
- Region of interest.
- Matching threshold.
- Timeout.
- Retry limit.
- Expected next state.
- Failure behavior.

The workflow engine must verify expected screen states before executing actions.

Do not blindly execute a fixed sequence of coordinates without screen validation.

## 7. Initial Game Workflow

Target workflow: Daily Predator Battle.

Expected game states:

- `QUEST_HOME`
- `DAILY_MENU`
- `QUEST_SELECTION`
- `TEAM_SELECTION`
- `IN_BATTLE`
- `PREDATOR_RATING`
- `BATTLE_RESULT`
- `TEAM_RESULT`
- `QUEST_COMPLETED`
- `UNKNOWN`

Expected execution flow:

1. Detect the quest home screen.
2. Open the Daily menu.
3. Select Predator Battle.
4. Select the configured difficulty and quest.
5. Detect the team selection screen.
6. Select Move Out.
7. Verify Auto Battle status.
8. Wait for the battle to finish.
9. Detect Predator Rating.
10. Continue to the result screen.
11. Determine whether another attempt is available.
12. Retry if permitted by the configured workflow.
13. Otherwise, continue and complete the workflow.

The actual workflow must be verified against real screenshots before relying on automatic execution. Since 2026-12-03 the user has enabled live execution from Flow Builder for user-built flows; the screen check before every tap remains mandatory, and the user is responsible for flows that spend resources.

Use bounded execution counters and image-based state detection initially. OCR-based remaining attempt detection can be added later.

## 8. Reliability and Safety Requirements

- Provide a dry-run mode that detects screens without sending input commands.
- Require explicit user action before starting automation.
- Stop execution when an unexpected screen appears.
- Stop when the device disconnects.
- Stop when a configured timeout is exceeded.
- Stop when the maximum execution or retry limit is reached.
- Never automatically purchase items or premium currency.
- Never automatically refill stamina without explicit configuration.
- Prevent multiple workers from controlling the same device simultaneously.
- Revalidate the current game state after resuming a paused workflow.
- Preserve useful diagnostic information when an error occurs.
- Do not implement anti-detection or anti-cheat bypass functionality.

## 9. Development Roadmap

### Phase 0 — Project Foundation

- Inspect the existing repository.
- Initialize the Python project if necessary.
- Configure uv, PySide6, Ruff, and Pytest.
- Establish the initial package structure.
- Configure application entry points.
- Create README.md and AGENTS.md.
- Document architecture decisions.

### Phase 1 — Desktop Application Shell

- Create the main application window.
- Implement sidebar navigation.
- Create placeholder pages.
- Implement the default dark theme.
- Establish reusable UI components.
- Configure application logging.

### Phase 2 — ADB Integration

- Implement the ADB client.
- Implement device discovery and connection.
- Implement screenshot capture.
- Build the Devices page.
- Display captured screenshots.
- Implement background workers.

### Phase 3 — Vision Engine

- Implement template loading.
- Implement template matching.
- Implement ROI detection.
- Display match results.
- Add screenshot-based unit tests.

### Phase 4 — Template Editor

- Implement screenshot capture and image import.
- Implement crop selection, zoom, and pan.
- Implement template management.
- Implement template matching tests through the GUI.

### Phase 5 — Workflow Engine

- Define workflow models and JSON schemas.
- Implement workflow validation.
- Implement action execution.
- Implement conditional branching and bounded loops.
- Implement pause, resume, cancellation, and timeout handling.
- Implement dry-run mode.

### Phase 6 — Daily Quest Automation

- Implement Predator Battle workflow.
- Verify screen transitions.
- Implement retry and completion logic.
- Add Beatdown Battle workflow after Predator Battle is stable.

### Phase 7 — Visual Workflow Editor and Teach Mode

- Implement workflow CRUD.
- Implement step configuration.
- Implement drag-and-drop step reordering.
- Implement template-to-action assignment.
- Implement workflow import and export.

### Phase 8 — Reliability and Distribution

- Improve error handling and diagnostics.
- Optimize screenshot polling and resource usage.
- Prepare Windows portable distribution.
- Configure GitHub Actions and releases.

## 10. Non-Goals

Do not implement the following in the initial version:

- Machine learning.
- OCR.
- AI API integration.
- Cloud infrastructure.
- User authentication.
- Database servers.
- Multi-device automation.
- Automatic scheduling.
- Automatic game updates.
- Game memory manipulation.
- Anti-cheat bypass.
- Support for other games.

## 11. Development Rules

- Inspect the repository before making changes.
- Preserve existing code and configuration where appropriate.
- Do not overwrite unrelated user changes.
- Work incrementally, one phase at a time.
- Do not implement future phases prematurely.
- Explain important architectural decisions.
- Ask for clarification when requirements are ambiguous.
- Keep dependencies minimal.
- Write tests for newly added or modified functionality.
- Run only relevant targeted tests during development.
- Do not run packaging or distribution builds unless explicitly requested.
- Update documentation when architecture or behavior changes.
- Do not create Git commits or push changes without permission.

## 12. Initial Task

Start with repository inspection and planning only.

1. Inspect the existing repository structure.
2. Identify existing files, dependencies, and configuration.
3. Check whether Python, uv, and ADB are available.
4. Review the proposed architecture.
5. Identify missing requirements and potential technical risks.
6. Propose a detailed implementation plan for Phase 0 and Phase 1.
7. Present the files that would be created or modified.
8. Explain the proposed GUI layout and module responsibilities.

Do not implement the automation engine or game workflows yet.

Wait for my approval before proceeding with implementation.
