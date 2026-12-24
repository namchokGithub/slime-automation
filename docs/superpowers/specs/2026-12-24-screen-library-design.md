# Reusable screens design (phase 2)

Date: 2026-12-24. Status: approved and implemented.

## Intent

Creating a flow takes too long because every step needs an open screenshot and a newly drawn box, even for a button that another flow already uses. Flow Builder names each image `<flow_id>__sNN_<role>`, so an image belongs to one step of one flow. The full screenshot is not saved.

The goal is to capture once and reuse anywhere. The game's buttons rarely move, so the app can also remember where each button is.

**Success:** a second flow that uses only existing buttons is built with no capture and no drawn box.

## Goals

- Save a screenshot as a named **Screen** and reuse it in any flow.
- Save a drawn box as a **Button** on that Screen, with its image and position.
- Add a step by clicking a Button on the Screen.
- Fill in the screen check and the search area without user input.
- Show which flows use a Button, and block deletion while a flow uses it.

## Non-goals

- Changing the engine, the workflow JSON format, or the existing guards.
- Scaling between resolutions. Phase 1 stops a run when the resolution differs.
- New step types, automatic Screen recognition, and Advanced settings. These are phase 3.
- Menu changes, the Library page, and live Dashboard runs. These are phase 4.
- Converting existing flows. They keep their own images and stay editable.

## Approaches

1. **Buttons belong to Screens, stored in the existing `TemplateStore` (recommended).** A Button is a template with a source Screen and a position. Existing templates remain valid. The cost is that one Button edit affects several flows.
2. **Screens and templates as separate libraries, as in `docs/new-enhance.md`.** This is less work, but the user must still pick the screen check and draw the search area for each step.
3. **Copy images from another flow.** This is the smallest change. Copies drift apart, and a changed button must be fixed in every flow.

## Data

```text
.slime-automation/screens/<uuid>.png     full screenshot at device resolution
.slime-automation/screens/<uuid>.json    name, resolution, marker (template key or null)
.slime-automation/templates/<uuid>.json  existing fields, plus optional key, screen, rect
```

- **Marker:** the Button or area that proves the game is on this Screen. It is optional.
- **Key:** a generated reference such as `btn_3fa92c10` that never changes. Workflows refer to the key, so renaming a Button does not break a flow. Templates without a key are still referred to by name.
- A Screen's resolution must match the flow's resolution.

## From Button to workflow steps

The generated steps keep their `sNN_wait` and `sNN_tap` IDs.

| Value | Source |
| --- | --- |
| `template` | The Button key |
| `expected_state` | The Screen marker, or the Button itself when there is no marker |
| `roi` for Find & Tap | The Button position plus a margin, clipped to the screen |
| `x`, `y` for Tap Position | The centre of the Button position |

The margin is half the Button's width and height on each side, and at least 40 pixels. The builder may adjust it after tests on BlueStacks.

In a synthetic 1920 × 1080 test on the Mac, searching for an absent image at multiple sizes took a median of 2,568 ms on the full screen and 43 ms in a 240 × 160 area. ADB capture time was not included.

Today Flow Builder locks any step whose template name it did not generate, or that has an ROI. `from_workflow` must instead recognize a step by its ID and structure. Steps with another structure stay locked.

## Flow Builder page

```text
+----------------------+---------------------------------------------+
| Steps                | Screen [Home v]  [Capture] [Open] [Rename]  |
|  1 Home > Daily      | +-----------------------------------------+ |
|  2 Daily > Predator  | |  [Daily]        [Shop]                  | |
|  3 Wait 2.0 s        | |        saved Buttons are outlined       | |
|                      | +-----------------------------------------+ |
| [Up][Down][Delete]   | Click a Button to select it.                |
|                      | Drag to create a new Button.                |
|                      | Button: Daily   Used by 2 flows             |
|                      | [Add step] [Edit Button] [Use as marker]    |
+----------------------+---------------------------------------------+
```

- **Capture** and **Open** create an unsaved Screen with a suggested name. The app saves it when the user adds the first Button.
- A click without a drag selects a Button. A drag draws a new one and asks only for its name.
- The step list shows the Screen and Button names.

## Editing and deleting

- Before saving a Button edit, the app lists the flows that use it.
- `roi`, `x`, and `y` are copied into workflow JSON, so moving a Button also rewrites those values in each listed flow. The app updates the flows first through `WorkflowStore.update`, then saves the Button. If a flow fails, the app names it and keeps the Button's old position, so redrawing the area finds and retries the remaining flows. A coordinate step is linked to its Button by the old centre point, which is why the Button is saved last.
- Two Buttons on one Screen cannot have the same name or the same centre point.
- A new capture can replace the image of a saved Screen with the same resolution. Buttons keep their images until the user redraws them.
- A Button or Screen cannot be deleted while a flow uses it, including inside conditions and loops.
- Saving a flow never deletes a Button. The existing cleanup covers only `<flow_id>__sNN_<role>` images.

## Code placement

- `storage/screens.py`: Screen records and images, with the same atomic writes as `TemplateStore`.
- `storage/buttons.py`: Button creation, usage lookup, moves, and delete protection across the three stores.
- `storage/templates.py`: the three optional fields.
- `engine/flow_builder.py`: steps with template references, search-area calculation, and Button lookup inside steps. No Qt.
- `engine/dryrun.py`: resolve templates by key, then by name.
- `ui/pages/flow_builder.py`: Screen selector and Button outlines.

## Delivery order

Each part ends with passing tests.

1. Screen store and optional template fields. Old template files still load.
2. Step conversion with shared references and search areas. Old flows round-trip unchanged.
3. Screen selector, Button outlines, and click to add.
4. Usage list, delete protection, and updates to affected flows.

## Checks on Windows

1. Capture a Screen, create two Buttons, and build a flow.
2. Restart the app. Build a second flow from the same Buttons without capturing or drawing.
3. Run both flows on BlueStacks.
4. Move a Button and confirm that both flows tap the new position.
5. Confirm that a Button in use cannot be deleted.
6. Open and run a flow made before this change.
