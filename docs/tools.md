# Tools guide

How to use the pages under **Tools**, and where the app keeps its files. For building flows, see [workflows.md](workflows.md).

Local data is stored under `.slime-automation/` in the working directory, which Git ignores. Run the app from the project root to keep using the same data.

## Library

### Test matching

1. Capture a screenshot on **Connect**.
2. Open **Tools → Library** and select one or more PNG files.
3. Choose **Test matching**. The strongest match for each template is shown when its score meets the threshold.

- By default, the app searches sizes from 50% to 200% in 2% steps, which can take several seconds per template. Turn off multiple sizes to search only the original size.
- To search part of the screen, enter all four ROI fields (X, Y, width, height) in screenshot pixels. The template must fit inside the ROI.
- Templates need visual detail. PNG alpha is ignored, so transparent pixels are treated as colors.
- The screenshot stays in memory and is cleared when the selected device changes.

### Save and manage images

Choose **Crop screenshot** to make a template from the captured screenshot, or **Import PNG** to use a local image. Drag a rectangle over the target or enter pixel coordinates. Use the zoom buttons, scrollbars, or middle-mouse drag to navigate. Enter a name, an optional category, and a threshold, then save.

Select a saved item to see its preview and the flows that use it. You can edit its details, recrop it, delete it, or choose **Use for matching**. An image that a saved flow uses cannot be renamed or deleted. Screens and Buttons are also listed; change them in Build Flow. Images and their metadata are stored under `.slime-automation/templates/`.

### Compare retry states

This tool compares saved templates with the latest device screenshot, selected PNG screenshots, or both. **Connect** can save captured PNGs for it. It shows the best scores and warns when more than one template meets the threshold for the same screenshot.

- Label examples as Available, Exhausted, or Other to check cross-matches and explore a threshold range. Changing the trial threshold updates the results without matching again. The suggested range covers only the labeled examples, so check it with more images.
- With multiple sizes on, it searches 20% to 200%, which helps with smaller screenshot files.
- Similarity scores do not read the number of remaining attempts. A shared `Left: x` template can also match when no attempts remain.
- The tool also tries to read the count with Windows OCR, using the selected available template to find the `Left: x` label. This is experimental and needs Windows English OCR support. Check the result against the screenshot. A count that cannot be read is shown as such.
- It does not check `battle_result`, change saved thresholds, change the retry check, or control the game.

## Dry run & retry check

A dry run tests a selected workflow on the selected device without sending game input. Before it starts, it checks that the templates and sub-workflows exist. It shows progress and the last 300 image checks: found, not found, not confirmed before the timeout, or skipped. You can pause, resume, and stop it.

**Check retry state (read-only)** needs one selected online device and saved templates named `battle_result`, `retry_available`, and `retry_exhausted`. It checks all three against one screenshot, using a fixed threshold of `0.80` and the multiscale setting. It reports available, exhausted, ambiguous, or unknown, and sends no game input. Calibrate the templates and threshold against real screenshots before using them for any automated retry decision. See [predator-observe.md](predator-observe.md).

When a dry run fails, the app tries to save a diagnostic screenshot under `.slime-automation/diagnostics/`. This page and **Logs** can show the image with its dimensions, the last started step, the failure reason, and the saved location. If saving fails, the preview is available from memory only. The screenshot is taken after the failure and can differ from the image used for matching. Delete saved files yourself when you no longer need them.

## Logs

Logs shows up to 1,000 messages from memory, with a severity filter and export. Image checks also appear here. After each run, a line such as `Image checks: 12 on 7 screenshots. Average times: screenshot 210 ms (longest 340), decode 11 ms (longest 14), search 28 ms (longest 160).` shows where the time went: taking the screenshot over ADB, reading the PNG, and searching for the image.

## Settings

| Setting | Effect |
| --- | --- |
| Theme | **Dark** (default) or **Light**. Applied on save and restored at the next launch. |
| Screenshot polling interval, Image matching | Used by new runs and dry runs. |
| Default threshold for new templates | Used when a new image is saved. |
| Default timeout for new steps, Default retries for new wait-for steps | Used for steps added in the dialog that the **Edit** button of Then, Else, or Steps opens. **+ Step** in Build Flow does not use them. |

A retry is one more attempt after a timeout, so zero means one attempt. Each attempt uses the step timeout, within the time limit of the whole workflow. Changing a default does not change saved workflows or a step that is already being edited. Without saved values, the defaults are 30 seconds and zero retries.
