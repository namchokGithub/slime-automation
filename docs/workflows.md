# Workflow engine

The engine is also available through the GUI: Workflows creates and edits definitions, Teach Mode adds template-based steps, and Dashboard starts explicit dry runs only. The GUI does not run live input workflows. Read-only Predator observation prototypes are provided in `workflows/predator_observe/`; no playable game workflow is provided or verified. See `docs/predator-observe.md`. Do not use it for unattended game automation until real transitions and safety rules have been validated.

`Workflow.model_validate_json()` validates JSON, and `Workflow.model_json_schema()` generates its schema; `workflow.schema.json` is the corresponding snapshot. Step IDs are unique within each workflow. Templates and workflows are referenced by IDs, which must be supplied in explicit mappings by the caller. Input actions require `expected_state` (a template ID); optional `expected_next` is checked after actual input. `tap_template` also requires a target template. A missing state, target, disconnection, timeout, recursion, or execution limit stops the run. Coordinate actions are bounds-checked by the ADB adapter.

Supported actions: `tap`, `tap_template`, `swipe`, `wait`, `wait_for`, `detect`, `condition`, `loop`, `run_workflow`, and `stop`. Loops and nesting are bounded by `count` and the root workflow `max_steps` and `timeout`. Condition steps contain `then` and `otherwise` lists. `wait_for` supports bounded `retry_limit`; retries only repeat detection, never an input action. Optional ROI `[x, y, width, height]` is in screenshot pixels. A `stop` step raises `WorkflowStopped`.

A small example (template IDs must be supplied by the caller):

```json
{
  "id": "example",
  "name": "Example",
  "timeout": 60,
  "max_steps": 10,
  "steps": [
    {"id": "wait_home", "action": "wait_for", "template": "home", "timeout": 10, "retry_limit": 1},
    {"id": "tap_button", "action": "tap_template", "expected_state": "home", "template": "button", "expected_next": "menu", "timeout": 10}
  ]
}
```

For dry runs pass `dry_run=True` explicitly to `WorkflowRunner.run`. Detection and branching run normally, but tap and swipe are skipped; expected-next verification is also skipped because the input was not sent. Call `pause()`, `resume()`, or `stop()` from another thread. Pause revalidates image detections before input; an in-flight ADB command cannot be interrupted and must finish or time out first. The global timeout continues while paused. On failure the adapter attempts a screenshot, retained in memory as `runner.last_diagnostic`; Dashboard also attempts to save it under `.slime-automation/diagnostics/`; failures while capturing it do not replace the original error.

The process-wide device guard prevents two engine workers in this application process from controlling the same serial concurrently. It does not coordinate with other applications or processes. Image matching cannot infer purchases or refill actions from arbitrary coordinates: callers must not enable live workflows that could perform them, and must review actual screen transitions before live operation. Phase 6 must implement and verify any additional restrictions and game-specific safety mechanisms before enabling real game workflows.

In the Workflows page, select a local workflow and choose **Edit / arrange steps**. Add or edit a step to configure its action, templates, timing, and applicable parameters in a form; condition branches and loop bodies have their own step lists. Built-in examples are read-only and can be duplicated first. The workflow is revalidated when saved, but template and sub-workflow references are resolved only when a dry run starts. Editing definitions does not send game input.

Dashboard shows image-check events for the current run and logs them to the in-memory Logs page. A missing image in a condition is a branch result and does not by itself mean the run failed. A wait timeout reports that the image was not confirmed; a dry run marks expected-next verification as skipped because no input was sent. On failure, Dashboard and Logs can preview the latest diagnostic captured after the failure; it is not necessarily the exact frame used for the failed match. A new run clears the current preview, while previously saved files remain on disk.
