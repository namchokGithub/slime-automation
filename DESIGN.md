# Design context

Slime Automation is a local Windows desktop utility. The frameless workspace uses a top bar with the Rimuru logo, Run, Build Flow, Connect, Tools, device status, and window controls. Drag empty space in the top bar to move the window or drag a window edge to resize it. Application dialogs use frameless styling and file dialogs use native styling. Windows 11 rounds the corners.

- **Run** opens at launch. Saved flows appear on the left. The workspace shows the selected flow, its target device, and the live run and stop controls. The activity strip shows steps, elapsed time, the outcome, and a failure image when available.
- **Build Flow** uses resizable panes for steps, the screenshot and saved Buttons, and the selected step settings. The editor supports keyboard reordering as well as drag and drop. Step settings use Action and Target lists and show only the fields that the action needs. Branch steps and repeated steps appear under their step in the step list. The Edit Flow menu holds rename, duplicate, delete, import, export, and JSON editing.
- **Connect** shows device discovery and selection first. Manual ADB connection settings and device screenshot tools are available in expandable sections.
- **Tools** contains Dry run & retry check, Library, Logs, and Settings. Library lists each Screen with its Buttons, then other images, and names the flows that use the selected item.

The default dark theme uses blue-gray surfaces and a light blue primary action. The light theme is available in Settings. Shared styles live in `src/slime_automation/ui/themes/`. `ui/style.py` selects Qt Fusion and an installed platform font.

Blocked actions, errors and results appear as InfoBar notifications at the top right of the content area. Info and success messages close after 4 seconds, warnings after 6, and errors after 8. Hovering pauses the timer. At most three are visible, and a repeated message shows a count instead of a second bar. Pages keep their last message in a status label, and every notification is logged. Windows drive and network paths are shortened to the file or folder name. Pages report through `notify()` in `ui/widgets/notifications.py`; progress messages stay on the page.

The shared Qt stylesheet provides consistent button, input, disabled, and keyboard-focus states across Run, Build Flow, Connect, and the tools. Content uses scrollable layouts when it exceeds the available window height.
