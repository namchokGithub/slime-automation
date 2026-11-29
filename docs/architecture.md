# Architecture

The application currently consists of a PySide6 Qt Widgets shell. `app.py` configures JSON logging and starts the application; `ui/main_window.py` owns the sidebar and page stack; `ui/pages/placeholder.py` supplies consistent placeholder pages; and `ui/themes/dark.qss` contains the dark theme. Qt uses its native window decorations.

The ADB client runs timeout-bounded subprocess commands without a shell, and always specifies the selected serial for device operations. The Devices page runs those operations in a QThread worker, prevents concurrent page requests, and cooperatively stops between commands when the window closes. The active command may continue until its timeout. Automation, vision and workflow execution are not implemented. Future automation logic should remain independent of the GUI, with background work communicating through Qt signals and using cooperative cancellation. This keeps the engine testable without a window and preserves a responsive interface.

Logging currently writes structured records to standard error. It does not persist execution logs; the Logs page is a placeholder. Automation controls are intentionally absent until implemented.
