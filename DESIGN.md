# Design context

Slime Automation is a local Windows desktop utility. The shell uses a Windows 11 Fluent style with dark (default) and light themes, a fixed sidebar and a flexible content area. A muted mint accent identifies navigation selection and status; text remains the primary indicator of state. Standard Qt widgets support familiar keyboard behavior. Shared visual rules live in `src/slime_automation/ui/themes/dark.qss` and `light.qss`, with SVG icons in `themes/icons/`. `ui/style.py` selects the Qt Fusion style and an installed platform font.

The main window is frameless. The sidebar runs the full height and holds the logo and name; the title bar covers only the content area and holds the minimize, maximize and close buttons. Drag the title bar or an empty part of the sidebar to move the window, and drag any window edge to resize it. Application dialogs have no title bar; file dialogs keep the native one. Windows 11 rounds the corners.

Blocked actions, errors and results appear as InfoBar notifications at the top right of the content area. Info and success messages close after 4 seconds, warnings after 6, and errors after 8. Hovering pauses the timer. At most three are visible, and a repeated message shows a count instead of a second bar. Pages keep their last message in a status label, and every notification is logged. Windows drive and network paths are shortened to the file or folder name. Pages report through `notify()` in `ui/widgets/notifications.py`; progress messages stay on the page.

The shared Qt stylesheet provides consistent button, input, disabled, and keyboard-focus states across the Dashboard, workflow editor, Teach Mode, Logs, Settings, and template tools. Content uses scrollable layouts when it exceeds the available window height.
