# Architecture

The application currently consists of a PySide6 Qt Widgets shell. `app.py` configures JSON logging and starts the application; `ui/main_window.py` owns the sidebar and page stack; `ui/pages/placeholder.py` supplies consistent placeholder pages; and `ui/themes/dark.qss` contains the dark theme. Qt uses its native window decorations.

Automation, device access, vision and workflow execution are not implemented. Future automation logic should remain independent of the GUI, with background work communicating through Qt signals and using cooperative cancellation. This keeps the engine testable without a window and preserves a responsive interface.

Logging currently writes structured records to standard error. It does not persist execution logs; the Logs page is a placeholder. Device connection and automation controls are intentionally absent until implemented.
