# Design context

Slime Automation is a local Windows desktop utility. The shell uses a restrained dark palette, a fixed sidebar and a flexible content area. A muted mint accent identifies navigation selection and status; text remains the primary indicator of state. Native window decorations and standard Qt widgets support familiar keyboard behavior. Placeholder pages explicitly identify unavailable functionality and do not present inactive automation controls as operational. Shared visual rules live in `src/slime_automation/ui/themes/dark.qss`.

The shared Qt stylesheet provides consistent button, input, disabled, and keyboard-focus states across the Dashboard, workflow editor, Teach Mode, Logs, Settings, and template tools. Content uses scrollable layouts when it exceeds the available window height.
