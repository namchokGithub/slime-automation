# Workflow engine

The engine is also available through the GUI: Build Flow builds and manages flows from screenshots, and the dry run and retry tool inspects workflows. Run executes saved local flows live on the explicitly selected device. Read-only Predator observation prototypes are provided in `workflows/predator_observe/`; no playable game workflow is provided or verified. See `docs/predator-observe.md`. Do not use it for unattended game automation until real transitions and safety rules have been validated.

`Workflow.model_validate_json()` validates JSON, and `Workflow.model_json_schema()` generates its schema; `workflow.schema.json` is the corresponding snapshot. Step IDs are unique within each workflow. Templates and workflows are referenced by IDs, which must be supplied in explicit mappings by the caller. `tap`, `tap_template`, and `swipe` require `expected_state` (a template ID); optional `expected_next` is checked after actual input. `tap` and `tap_template` check the screen once, or keep checking for up to `wait_limit` seconds until the required screen and the target are both found. `tap_template` also requires a target template. A missing state, target, disconnection, timeout, recursion, or execution limit stops the run. Coordinate actions are bounds-checked by the ADB adapter.

An optional workflow `resolution` `[width, height]` records the screen size that the steps were made for. Before the first step, the runner compares it with the size of a device screenshot, and does the same for every sub-workflow the run can reach. A difference stops both live and dry runs with no input sent. A workflow without `resolution` runs without this check.

Supported actions: `tap`, `tap_template`, `swipe`, `tap_center`, `press_key`, `wait`, `wait_for`, `detect`, `condition`, `loop`, `retry`, `run_workflow`, and `stop`. Loops, retries, and nesting are bounded by `count` and the root workflow `max_steps` and `timeout`. Condition steps contain `then` and `otherwise` lists. `wait_for` supports bounded `retry_limit`; retries only repeat detection, never an input action. Optional ROI `[x, y, width, height]` is in screenshot pixels. A `stop` step raises `WorkflowStopped`.

`tap_center` and `press_key` are the exceptions to checking the screen before input, by user decision (2026-12-25). They have no `expected_state` and send the input whatever is on the screen, so put a `wait_for` step before them when the screen matters. `tap_center` taps the middle of the current screen. `press_key` sends one Android key through ADB: Back, Enter, Space, Tab, an arrow, a letter, or a digit. A key that BlueStacks itself maps to a control may not work this way, because BlueStacks reads those from its own window.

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

For dry runs pass `dry_run=True` explicitly to `WorkflowRunner.run`. Detection and branching run normally, but all input is skipped; expected-next verification is also skipped because the input was not sent. Call `pause()`, `resume()`, or `stop()` from another thread. Pause revalidates image detections before input; an in-flight ADB command cannot be interrupted and must finish or time out first. The global timeout continues while paused. On failure the adapter attempts a screenshot, retained in memory as `runner.last_diagnostic`; the app also attempts to save it under `.slime-automation/diagnostics/`; failures while capturing it do not replace the original error.

The process-wide device guard prevents two engine workers in this application process from controlling the same serial concurrently. It does not coordinate with other applications or processes. Image matching cannot infer purchases or refill actions from arbitrary coordinates. Live runs from Flow Builder are enabled by user decision (2026-12-03): the user is responsible for flows that could spend resources and should review actual screen transitions first. Additional game-specific safety mechanisms remain future work.

Dry run & retry check shows image-check events for the current run and logs them to the in-memory Logs page. A missing image in a condition is a branch result and does not by itself mean the run failed. A wait timeout reports that the image was not confirmed; a dry run marks expected-next verification as skipped because no input was sent. On failure, Dry run & retry check and Logs can preview the latest diagnostic captured after the failure; it is not necessarily the exact frame used for the failed match. A new run clears the current preview, while previously saved files remain on disk.

## Flow Builder

Flow Builder edits ordinary workflow JSON and templates; it does not add a new format. Each visual step becomes fixed workflow steps with a stable two-digit number `NN` assigned when the step is created (reordering does not rename anything):

| Visual step | Generated steps |
| --- | --- |
| Find & Tap | `sNN_wait` (`wait_for` the tap image), then `sNN_tap` (`tap_template`; `expected_state` is the tap image or a separate screen-check image) |
| Tap Position | `sNN_wait` (`wait_for` the screen-check image), then `sNN_tap` (`tap` at the box centre with that `expected_state`) |
| Wait for Image | `sNN_wait` (`wait_for` the image) with no `sNN_tap` after it |
| Wait | `sNN_delay` (`wait`) |
| Condition | `sNN_cond` (`condition` on the drawn image, with the **Then** and **Else** steps as `then` and `otherwise`) |
| Repeat | `sNN_loop` (`loop`, 1–100 times) |
| Retry | `sNN_retry` (`retry`, 1–100 tries) |
| Tap Center | `sNN_center` (`tap_center`), no screen check |
| Press Key | `sNN_key` (`press_key`), no screen check |
| Run Flow | `sNN_flow` (`run_workflow`) |

A **Condition** step looks for its image for the time in **Wait up to**. It starts **Then** as soon as the image appears, and **Else** when the time ends. New conditions wait 5 seconds. **Check once** (0) looks at the screen one time, which is also what conditions saved by older versions do. A long wait slows down every round of a repeat that ends in **Else**. The time counts toward the time limit of the flow, and is saved as `timeout` on the `condition` step. Older app versions refuse a flow with this field; it is left out when the value is 0. **Then** and **Else** open a step editor with a form for each engine action, and either branch may be empty. The step list shows the first five steps of each branch under the condition. Branch steps can use any engine action and any saved template.

A **Repeat** step runs the steps inside it a set number of times. Edit them in the step list or with **Steps · Edit**. It needs at least one step.

A **Retry** step runs the steps inside it until the image in **Until** appears, for at most the number of **Tries**. New retries have 3 tries.

- It looks at the screen once before the first try. If the image is already there, the steps inside do not run.
- After each try it waits for the image for the time in **Wait up to** (5 seconds in new steps), and ends as soon as the image appears.
- A step inside that does not find its image only ends that try: the retry then looks for its own image and tries again. Stop, a lost device, and the time and step limits of a flow still end the run.
- If the image never appears, **Stop the run** ends the run with an error, and **Continue** goes on with the next step.
- A tap inside waits its full **Wait up to** time in every try that does not find its target, so 5 seconds suits it better than 30.
- A dry run does the steps inside once and does not look for the image, because nothing is tapped.

It is saved as a `retry` step with `template`, `timeout`, `count`, `steps`, and `on_failure` (`stop` or `continue`). Older app versions refuse a flow with this step.

A **Run Flow** step runs another saved flow, so one flow can combine several. The list leaves out flows that would call the open flow again. The other flow runs as it was last saved. Its time counts toward the time limit of the flow that runs it, so raise **Time limit** in **⋯ > Flow settings** for a combined flow. A called flow also stops at its own time limit. The limit is 600 seconds in a new flow and at most 86400 seconds (24 hours). One step can wait for up to 3600 seconds. Older app versions refuse a flow with a limit above 3600 seconds. All flows in one run must have the same resolution.

### Copying steps

**Duplicate** in the right-click menu of a step (Ctrl+D) copies it below itself, with its own images and settings. It also works before the flow is saved, but the step must be complete.

**Disable** in the same menu (Ctrl+E) keeps a step in the flow, but Run flow and Dry run skip it and everything inside it. **Enable** turns it on again. **Test step** runs a disabled step. A flow whose steps are all disabled does not run. The step is saved with `"enabled": false`. Steps that are on have no such field, so older app versions can still open flows without disabled steps, but they refuse a flow that has one.

The steps inside a condition, a repeat, or a retry have their own rows below it. Select one to edit, duplicate, move, disable, delete, or test it. **+ Step** then adds the new step after it, in the same branch, and **Then** and **Else** add to the end of theirs. To add a main step again, select a main step first. The settings of these inside steps work like those of a main step: choose a target in the same way, and every change applies at once. Three things differ:

- They use saved Buttons or images only. An area that you draw becomes a Button.
- A tap keeps two times. **Wait up to** is how long it looks for its screen check and its target, and **Next screen** is how long it waits for the next screen after the tap. The run stops if the target does not appear in time. New taps wait 30 seconds. **Check once** (0) looks at the screen one time, which is also what taps saved by older versions do. The time is saved as `wait_limit` on the `tap` or `tap_template` step. Older app versions refuse a flow with this field; it is left out when the value is 0.
- **Edit in a form…** shows every field. Swipe, Detect, Stop, steps with retries, and values outside the range of the settings can only be changed there.

Dragging moves main steps only, with everything inside them.

During a run of the open flow, a green outline in the list marks the step that is running. For a step that runs another flow, it stays on that step. It needs the flow to have no unsaved changes when the run starts.

**+ Step > From another flow…** copies steps of other saved flows after the selected step, or to the end when no step is selected. Search by step, Button, or flow name. The other flow does not change, and the open flow must be saved to keep the copies.

- A Button stays shared: moving it later updates every flow that uses it. Its step looks around the Button's position first and then on the whole screen, so a **Next** or **OK** button that looks the same is also found in another place.
- An image that was drawn for one step is copied, also when it is used inside a condition or repeat. The copy belongs to the open flow.
- A step cannot be added when it was made for another resolution, an image is missing, it was not made in Build Flow, or it would make the flow run itself.

### Managing flows

Click the flow name at the top to open another flow. The list shows the last changed flow first, with its ID, number of steps, and date. Type to search by name or ID, then press Enter or click. Run has the same search above **Saved flows**.

The **⋯** menu beside **New flow** works on the open flow, except **Combine flows** and **Import**. **Duplicate**, **Export**, and **Edit JSON** save it first if it has changes.

- **Rename** changes the display name and saves only that. The flow ID never changes, because other flows refer to it.
- **Duplicate** copies the flow and the images that belong to it. The copy uses the same Screens and Buttons.
- **Combine flows** makes a new flow with copies of all steps of two or more saved flows. Click the flows to add, in order; the same flow can be added more than once. The new flow opens unsaved, so check it and choose **Save flow**. The chosen flows do not change, and later changes to them do not reach the new flow. To keep that link, use **Run Flow** steps instead. Buttons stay shared, and images that were drawn for one step are copied. The new time limit is the sum of the limits, up to 86400 seconds. A workflow file holds at most 100 main steps, and a main tap counts as two. A flow cannot be added when it was made for another resolution than the others, an image or a flow that it runs is missing, or it has a step that was not made in Build Flow. The list says why.
- **Delete** removes the flow and its own images. It is refused while another flow runs this one. Screens, Buttons, and images that another flow uses are kept.
- **Export** writes a ZIP file with the flow, every flow it runs, their images, and the Screens of the Buttons they use, with all Buttons on those Screens. It is refused if an image or a flow is missing.
- **Import** accepts that ZIP file, or a workflow JSON file without images. An import never changes local data. Anything that is already here and identical is reused. A flow, Screen, or image that differs from the local one is added as a numbered copy, such as `daily_2`, and the imported flow uses the copy. If an import fails, everything it added is removed.
- **Edit JSON** changes any field except the flow ID.

Run lists the steps of the selected flow and shows the state and time of each one during a run. A step is **Done** when the engine finished it without an error. For a tap without a next screen, that means the tap was sent, not that the game reacted.

Run also has **Import** and **Export** under its flow list. There, **Export** writes the selected flow as it was last saved, and **Import** selects the new flow without opening it in Build Flow.

### Screens and Buttons

A Screen is a saved device screenshot. A Button is a named area on a Screen. Any flow with the same resolution can use them.

1. Select a saved Screen, or use **Capture** or **Open…**. The app compares a new image with the saved Screens of the same resolution and selects the one it recognizes. A Screen is recognized by its marker, or by all of its Buttons if it has no marker. If the choice is wrong, select **New Screen from this image**.
2. With **Draw target**, drag over a button and name it. The first Button also saves the Screen.
3. Add a step with **+ Step**. A step without a target uses the next Button that you draw. To use a saved Button, choose it in **Target**, which lists the Buttons on the current Screen, or click it on the image. A click gives it to a selected step that has no target yet. When the step already has a target, a click only selects the Button, and **Use in this step** changes the target. If the selected step does not use an image, or no step is selected, the next image step that you add uses the Button. Right-click a Button on the image to open its menu without changing the step.
4. To use a Button for the screen check or the next screen, click **Draw** beside that setting in **Advanced settings**, then click the Button. The Button can be on another Screen.

**Edit > Use as this Screen's marker** sets the area that proves the game is on this Screen. Steps whose target you then choose on that Screen check for the marker first, unless the step already has its own screen check.

A step that uses a Button stores the Button key, such as `btn_0123456789ab`, instead of a generated template name. **Find & Tap**, **Wait for Image**, **Condition**, and **Retry** look around the Button first. If it is not there, they search the whole screen on the same screenshot, so a Button that moved is still found. They can then also find another button that looks the same while the right one is not on the screen; for taps, a screen check in **Advanced settings** at least makes sure that the right screen is shown. The `roi` is the Button area plus half its size on each side, and at least 40 pixels. **Tap Position** taps the middle of the Button.

To change a Button, click it on the image. Handles appear around it.

- **Resize** by dragging an edge or a corner. **Move** it by dragging inside it while **Select** is on. **Edit > Redraw area** draws it again. Each of these changes the position and image of the Button in every flow that uses it, and asks first when a flow other than the open one does. Undo does not reverse it; drag the Button back instead. If a flow cannot be updated, the Button keeps its old position, and you can try again.
- **Delete** it with the Delete key or **Edit > Delete**. Steps of the open flow that used it then need a new target, and **Undo** brings the Button back. If the saved version of the open flow uses the Button, its file is deleted when you save, so closing the flow without saving keeps the Button. A Button that another flow uses cannot be deleted; the message names those flows.
- **Rename** it with **Edit > Rename…**. Flows are not affected.

You cannot delete a Screen while a saved flow or the open flow uses one of its Buttons.

If the game's appearance changes, capture the screen again and use **⋯ > Replace saved image with this one** above the screenshot. Then redraw the Buttons that changed.

The **Draw** buttons in **Advanced settings** can also create an image for one step only: click one, then drag over the area. Each click draws one area, and the selected step uses it at once. Click the area to move, resize, or delete it like a Button; Undo reverses these changes. The area is shown when the open image contains it.

### Step images and settings

**Action** sets the type of step and shows only the settings that type needs. Changing the action keeps the target when the new action also uses one, and clears the step name and the steps inside it.

**+ Step** adds a step after the selected one. **Insert before** and **Insert after** in the right-click menu of a step add one at that place. A change in the settings applies to the selected step at once, and **Save flow** writes the flow to disk. A step that still needs something shows a warning in the list and in its settings. Save, Run flow, and Dry run select the first such step and stop until it is complete.

**Undo** (Ctrl+Z) reverses the last change to the steps or the time limit, up to 100 changes. **⋯ > Redo** (Ctrl+Y) restores it. Undo also works after a save, but not after another flow is opened. It does not reverse changes to Screens and Buttons.

**Advanced settings** holds the screen check, the next-screen check, the wait limit, and the match threshold. It is closed at first, and the text below it names every setting that differs from the default. Choosing an area for the screen check or the next screen turns on that setting. Turning on a setting that has no image yet starts **Draw** for it.

An optional next-screen image becomes `expected_next`. An optional step name is stored as `name` on the tap, wait, or condition step. Images for one step only are named `<flow_id>__sNN_<target|check|next>` with category equal to the flow ID; Save deletes only templates in that category that the flow no longer uses, and refuses names already used by templates outside the flow. Steps not made in Flow Builder are kept unchanged and shown as locked rows. A flow can have at most 99 builder steps. The runner checks screens at a fixed 0.80, so the Flow Builder threshold range is 0.80–1.00. Flow IDs are limited to 64 characters so template names fit the 80-character identifier limit.

Drag steps in the list, or use Alt+Up and Alt+Down, to reorder them. Right-click a step to insert another one, or to duplicate, move, or delete it. Drawing an area replaces only that image and keeps the others. Zoom the screenshot with the zoom buttons or Ctrl and the mouse wheel. To move a zoomed screenshot, choose **Select** and drag it, or drag with the middle mouse button at any time. A click uses a Button with either tool.

Loaded images are normalized in memory to the device resolution (remembered as `target_resolution` in `preferences.json`). It comes from captures, saved Screens, and the open flow. When it is not known, Build Flow reads it from the selected device, or asks for it and suggests the size of the image. Click the size under the screenshot to change it. Captures from the device are already native. The first box you add to a flow records that resolution in the flow, and the flow then rejects boxes from screenshots of another size. Opening a flow restores its resolution as the target size. A flow saved before this check existed shows a warning when opened. Redraw one of its steps and save to record the resolution. JPG input is accepted but may match less reliably.

**Test step** runs only that step's generated steps, including the branch that matches for a condition, every round of a repeat, the tries of a retry, and the saved version of any flow it runs; unsaved crops are written to `.slime-automation/tmp/` for the test and deleted afterwards. **Dry run** saves the flow and checks its images on the device without sending taps or keys, so it needs no confirmation. The game stays on the same screen, so a flow with several screens stops at the first step that needs the next one. **Run flow** saves first, then resolves referenced templates and sub-workflows before starting. **Test step** and **Run flow** send real input after a confirmation shown once per device per session. Run also uses that preflight and the same worker, confirmation, and stop controls. It executes the saved version and leaves unsaved editor changes intact. During live execution, flow editing, device changes, and dry runs are disabled.
