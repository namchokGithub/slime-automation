# Block editor implementation plan

Status: proposal, waiting for approval. Nothing in this plan is implemented. Repository facts were read at commit `43bed89`; package facts were read from PyPI and npm on 2027-01-01.

**Goal:** let users build flows by snapping blocks together, while the current engine, ADB, image matching, and local files stay as they are.

**Result for the user:** the **Build Flow** tab shows a block library, a workspace, and an inspector. Flows made in either editor are the same workflow JSON files, so Run, Export, and the current Build Flow keep working with them.

## 1. Decisions

| # | Decision | Reason |
| --- | --- | --- |
| D1 | Workflow JSON stays the only definition of a flow. No Blockly data is saved in it. | Two copies of the logic can disagree. The model also refuses unknown fields (`extra="forbid"`), so older app versions would reject an extended file. |
| D2 | A small separate file keeps the view: positions, collapsed blocks, and parked blocks. | A flow opens and runs without it. |
| D3 | A pure Python module converts between a workflow and a tree of blocks. JavaScript only draws and edits the tree. | One converter, one validator, and no Blockly types in storage. |
| D4 | The library and workspace are web. The inspector and the screenshot area stay native Qt. | `FitCropView`, capture, normalization, and the Button library already work. Screenshots then never cross the bridge. |
| D5 | The editor changes no engine code in the MVP. | Every requested MVP block maps to an existing action (section 5). |
| D6 | One editor is active at a time, chosen in Settings and applied at restart. | Two live drafts of one file are avoided, and WebEngine must be set up before `QApplication` exists. |
| D7 | The compiled editor is committed. Node.js is needed only to change the TypeScript. | The app starts from source on Windows with `uv` today. Users should not need Node.js. |

**Alternative considered: improve the native step list.** It adds no dependency and no second language, and it already nests, reorders, and disables steps. It does not give free snapping or a canvas. Phase 0 therefore includes a user trial before the larger investment.

## 2. Current system assessment

### What exists

| Area | Today | Use in this plan |
| --- | --- | --- |
| Models (`engine/models.py`) | 13 strict actions in a closed union; lists of 1–100 steps; loops and retries up to 100; unique step IDs; run limit 24 hours | Unchanged. The validator of every save and run |
| Runner (`engine/runner.py`) | Pause, resume, stop, step and time limits, resolution check, diagnostics, `on_progress` with the full nesting path | Unchanged. Gives block highlighting |
| Preflight (`engine/dryrun.py`) | Resolves images and called flows, refuses recursion | Reused by **Validate** |
| Conversion (`engine/flow_builder.py`, 1,046 lines) | Pure functions between workflow steps and `VisualStep` | Nested-step helpers, IDs, and Button moves are reused |
| Storage | Atomic writes, conflict check against the bytes that were read, Button usage lookup, ZIP export and import | Reused |
| Build Flow page (`ui/pages/flow_builder.py`, 4,931 lines) | Editor, screenshots, Button management, file operations, and the live run worker in one class | Parts are extracted in Phase 1 |
| Run page | Uses 16 members of `FlowBuilderPage` | Must move to the extracted parts first |

### What makes integration hard

1. **The run worker belongs to the old page.** `FlowBuilderPage` owns `FlowRunWorker`, the live confirmation, and the diagnostics, and Run depends on that page. The new editor cannot run a flow safely until this is shared.
2. **One main tap is two engine steps.** Build Flow writes `wait_for` plus `tap_template` or `tap` for a main tap, but one step with `wait_limit` for a nested tap. Free dragging moves taps between those levels. Section 6 defines the rule.
3. **The current editor locks what it did not create.** For example, a main tap with its own `wait_limit`, a main swipe, or a pair with two different times becomes a locked row.
4. **WebEngine is a new, large dependency** (section 9), and it is no longer part of `PySide6-Addons` since 6.12.
5. **The window is frameless** with its own edge resizing and corner rounding. A web view in such a window must be tried on Windows.

### Round-trip check

A read-only script converted all 9 bundled workflows with `from_workflow` and `to_workflow_data`. All 9 came back equal, with 11 steps as locked rows. No user flows exist on the development Mac, so none were checked. Hand-made cases found one loss: when the two steps of a tap pair have the same name, the name of the `wait_for` step is dropped. The new converter must keep it.

### Must stay compatible

- Workflow JSON, templates, Screens, Buttons, `preferences.json`, and ZIP bundles.
- Flows opened in the current editor after the new editor saved them.
- Live confirmation once per device per session, device locks, resolution checks, and all limits.
- `tap_center` and `press_key` as the only inputs without a screen check.
- Pixel coordinates with a recorded `resolution`. The engine has no normalized (0–1) coordinates; "normalized" in this app means that a loaded image is scaled to the device resolution. This plan keeps that.

## 3. Architecture

```text
 Web page (TypeScript + Blockly)                Python (Qt main thread)
┌───────────────────────────────┐  JSON text  ┌────────────────────────────────┐
│ Block library │ Workspace     │◄───────────►│ bridge.py   message validation │
│ node tree ⇄ Blockly blocks    │ QWebChannel │      │                         │
└───────────────────────────────┘             │ engine/block_document.py       │
         ▲ small thumbnails                   │   blocks ⇄ Workflow (pure)     │
         └── slime-editor:// (read only)      │      │                         │
                                              │ storage: workflow + view file  │
 Native: Inspector, screenshot area ─────────►│ ButtonLibrary, TemplateStore   │
                                              │ RunSession ─► FlowRunWorker    │
                                              └───────────────────│────────────┘
                                                     QThread: WorkflowRunner,
                                                     ADB, OpenCV (unchanged)
```

### Module responsibilities

| Concern | Module | Owns | Must not do |
| --- | --- | --- | --- |
| Visual editor | `editor/src/*.ts` | Blocks, toolbox, theme, undo, copy and paste, collapse | Validate workflows, know file paths, run anything |
| Bridge | `ui/block_editor/bridge.py` | Message models, revision numbers, size limit | Hold business rules |
| Web host | `ui/block_editor/web_view.py` | Profile, URL scheme, navigation block, crash recovery | Know about workflows |
| Converter | `engine/block_document.py` | `to_document`, `to_workflow`, step IDs, problems per block | Import Qt, ADB, or storage |
| View file | `storage/editor_views.py` | Positions, collapsed blocks, parked blocks | Store anything that a run needs |
| Validation | `engine/models.py`, `engine/dryrun.py` | Unchanged | – |
| Screens and images | `ui/block_editor/screen_panel.py` over `ButtonLibrary` | Capture, draw, and choose | Write workflow files |
| Inspector | `ui/block_editor/inspector.py` | Settings of the selected block | Change the tree directly; it sends a patch |
| Execution | `ui/run_session.py` | Worker, confirmation, pause, stop, diagnostics, progress signals | Know which editor is open |

### Who owns the draft

Blockly owns the state while a flow is open, because its undo history must cover every change. Python keeps the last accepted document.

1. After an edit, the page waits 150 ms and sends the whole tree with a revision number.
2. Python parses it, converts it, and answers with the problems and the step ID of each block. Older revisions are dropped.
3. An inspector change is sent to the page as a patch. The page applies it as one undoable Blockly event, and the new tree returns by rule 1.
4. **Save**, **Dry run**, **Run**, and **Test block** first ask the page for its current tree and wait for that exact answer. With no answer in 3 seconds, the action stops with an error. Python never saves or runs an older tree without saying so.
5. If the web process stops, Python loads the page again with the last accepted document and says that the undo history is gone.

## 4. Data contracts

### Block document (Python, in memory)

```python
@dataclass(frozen=True)
class BlockNode:
    uid: str                     # Blockly block ID; not saved in the workflow
    step: dict                   # one engine step without its inner steps
    wait_name: str | None        # name of the paired wait_for; None means no pair
    branches: dict[str, tuple[BlockNode, ...]]   # "steps", "then", "otherwise"

@dataclass(frozen=True)
class FlowDocument:
    flow_id: str
    name: str
    timeout: float
    max_steps: int
    resolution: tuple[int, int] | None
    main: tuple[BlockNode, ...]                  # under "When flow starts"
    parked: tuple[tuple[BlockNode, ...], ...]    # stacks that are not connected

def to_document(workflow: Workflow) -> FlowDocument: ...
def to_workflow(document: FlowDocument, known_ids: Mapping[str, str]) -> Converted: ...
```

`Converted` holds the workflow or `None`, the problems (`uid`, text), and the step ID of every `uid`. `step` keeps every engine field, including fields that no control shows, such as `retry_limit`. A block may lack a target while it is being made; it is then a problem, not a crash.

**Invariant:** `to_workflow(to_document(w))` equals `w` for every valid workflow. Because the action union is closed, each of the 13 actions has a block and no locked rows are needed.

### View file

`.slime-automation/editor/<flow_id>.json`. It is outside `workflows/` because `WorkflowStore.list` reads every `*.json` below that folder.

```json
{
  "version": 1,
  "workflow_sha256": "…",
  "collapsed": ["s04_loop"],
  "viewport": {"x": 0, "y": 0, "scale": 0.9},
  "main": {"x": 40, "y": 40},
  "parked": [{"x": 520, "y": 80, "blocks": [{"step": {"action": "wait", "seconds": 2.0}}]}]
}
```

- A missing, unreadable, or newer file gives the automatic layout and a log entry. An unreadable or newer file is renamed, not overwritten.
- If the hash differs, the flow was changed elsewhere. The view is applied to the step IDs that still exist, and parked blocks are kept.
- It is written after the workflow. A failure is a warning, because the flow itself is saved.
- Parked blocks are the only content that exists just here. They never run and are not exported, and the editor says so on the block.

### Bridge messages

One `QObject` with one slot, `receive(str)`, and one signal, `send(str)`. Each message is JSON with `protocol`, `type`, and a payload, checked by a strict Pydantic union.

| Page to Python | Python to page |
| --- | --- |
| `ready` | `load` (document, view, names, theme, read-only) |
| `changed` (revision, tree, view, optional request ID) | `accepted` (revision, step IDs, problems) |
| `selected` (uid or none) | `patch` (uid, step fields) |
| `choose_target` (uid, role) | `names` (Buttons, Screens, flows) |
| `command` (one of a fixed list: save, run, stop, …) | `flush` (request ID), `run_state` (uid states), `theme`, `focus` |

A message over 2 MB (the limit of a workflow file), with an unknown type, or with another protocol version is refused and logged without its content. Live input is never started by a message alone: `command: run` goes through the same native confirmation as the button.

## 5. Blocks and engine compatibility

Supported means that the engine needs no change.

| Block | Shape | Engine step | Status |
| --- | --- | --- | --- |
| **When flow starts** | Hat, exactly one, cannot be deleted | Workflow `name`, `timeout`, `max_steps`, `resolution` | Supported |
| **Find & Tap** | Statement | `wait_for` + `tap_template` at the main level, `tap_template` with `wait_limit` inside a block | Supported |
| **Tap Position** | Statement | The same with `tap`. Needs a screen check | Supported |
| **Swipe** | Statement | `swipe`. Needs a screen check, checked once | Supported. It cannot wait for its screen; add **Wait for Image** before it. New drawing gesture needed |
| **Tap Center**, **Press Key** | Statement | `tap_center`, `press_key` | Supported. Not in the request, but existing flows use them |
| **Image Found** | Condition that plugs into If / Else and Repeat Until | Their `template`, `roi`, `threshold` | Supported only as a plug |
| **Screen Is** | Condition, same plug | The marker Button of the Screen as `template` | Supported when the Screen has a marker. Without one, the block asks for it |
| **Wait for Image** | Statement | `wait_for` | Supported |
| **Check Image Once** | Statement, under *More* | `detect`; stops the run if missing | Supported. For existing flows |
| **Wait** | Statement | `wait` | Supported, up to 3,600 s |
| **If / Else** | Two inner lists | `condition` | Supported. One image; **Else** covers "not found" |
| **Repeat** | One inner list | `loop` | Supported, 1–100 rounds |
| **Repeat Until** | One inner list | `retry` | Supported, with the differences below |
| **Stop Flow** | Cap, nothing connects below | `stop` | Supported. It ends the whole run, also the flow that called this one, and the result says "Stopped" |
| **Run Sub-workflow** | Statement | `run_workflow` | Supported. The list leaves out flows that would call this one |
| **Set / Change Variable**, comparison, and logic | – | None | New engine work. Not in this plan |

Differences that the block text must show:

- **Repeat Until** always has a limit of 1–100 tries. It checks the image before the first try, and a missing image inside only ends that try. When the image never appears, it stops the run or continues, as chosen. A dry run does the inner blocks once.
- **Image Found** and **Screen Is** save the same data. After reopening, the block is **Screen Is** when the image is the current marker of a Screen, and **Image Found** otherwise. The run is the same.

Possible later engine changes, each with its own approval: a wait for swipes, a "finished" result for **Stop Flow**, "not found" and combined conditions, breakpoints, and variables.

## 6. Conversion rules

1. **Reading a pair.** `sNN_wait` followed by `sNN_tap` becomes one block under the same conditions as `_parse_pair` today. Anything else becomes one block per step.
2. **Writing a main tap.** It is written as a pair when its two times are equal. Otherwise it is one step with `wait_limit`, which runs correctly and appears as a locked row in the current editor.
3. **Moving a tap between levels.**

   | Move | Change |
   | --- | --- |
   | Main to inside | `wait_limit` and `timeout` both take the time of the pair |
   | Inside to main, equal times | Becomes a pair |
   | Inside to main, different times or **Check once** | Stays one step; no time changes |

4. **Step IDs.** A block keeps its ID while its level and action stay the same, so highlighting and the view file stay stable. New, pasted, and moved blocks get `sNN_…` at the main level and `sNN_stepK` inside, with numbers that no step or image of the flow uses. A pasted block never keeps the ID of its source.
5. **Images.** Buttons stay shared. Drawing makes a Button by default. An area for one step keeps its image name when the block moves, and a copy gets a copied image.
6. **Limits.** At most 100 engine steps in a list, and a main pair counts as two. Going over is a problem on the block, not a failed save with a long message.

## 7. User flow and layout

**First flow:** New flow → the **When flow starts** block is there → drag **Find & Tap** under it → **Choose target** opens the screenshot → capture, then draw or click a Button → back to the blocks with the target set → **Run flow**.

```text
┌────────────────────────────────────────────────────────────────────────────┐
│ Run  Build Flow  Connect  Tools ▾               ● Device connected   – □ × │
├────────────────────────────────────────────────────────────────────────────┤
│ Daily quest ▾   New flow  ⋯            Undo  Redo   Blocks | Screen   Save │
├───────────┬──────────────────────────────────────────┬─────────────────────┤
│ Search    │ ⚑ When flow starts                       │ Find & Tap          │
│ Actions   │ ├ Find & Tap [▣ Daily]                   │ ┌─────────────────┐ │
│ Detection │ ├ Repeat Until ⟨Image Found [▣ Done]⟩    │ │ target preview  │ │
│ Control   │ │   up to 3 tries                        │ └─────────────────┘ │
│ Workflows │ │  ├ Find & Tap [▣ Next]                 │ Choose target       │
│ More      │ │  └ Wait 2 s                            │ Wait up to   30 s   │
│           │ └ Stop Flow                              │ ▸ Advanced settings │
│           │                              −  100%  +  ⤢│                     │
├───────────┴──────────────────────────────────────────┴─────────────────────┤
│ Status text                     Validate  Test block  Dry run   Run flow   │
└────────────────────────────────────────────────────────────────────────────┘
```

- **Screen** replaces the workspace with the native screenshot area and keeps the inspector, so a region is drawn at a useful size.
- **Sizes:** library 200 px (collapsible), inspector 320 px (260–480). Under 1,000 px the inspector becomes a drawer. The window minimum of 680 px stays. Sizes are remembered.
- **On a block:** name, thumbnail, and the one value that matters (seconds, rounds, tries). Everything else is in the inspector, and rare fields are under **Advanced settings**, closed at first.
- **States:** empty workspace with one hint and **Add Find & Tap**; loading with a 10 s limit, then **Try again** and **Use the classic editor**; disabled blocks muted with a label; errors with an icon and text, never color alone; read-only during a run.
- **Look:** the surfaces and blue accent of `DESIGN.md`, flat blocks, 8 px corners, a category stripe and icon instead of full-color blocks. It uses a custom renderer theme, not the Scratch palette or sounds.
- **Keyboard:** Blockly 13 has keyboard navigation and screen reader support by default. The shortcuts of the current editor (Ctrl+Z, Ctrl+Y, Ctrl+D, Ctrl+E, Delete) keep their meaning.

## 8. Execution and debugging

| Feature | Source | Phase |
| --- | --- | --- |
| Validate | Converter, model, and `prepare_dry_run`; no device | 6 |
| Dry run, Run, Stop | Existing behavior through `RunSession` | 6 |
| Pause, Resume | The runner has both; only Dry run & retry check shows them today. The time limit keeps counting, and the editor says so | 6 |
| Test block | Existing `test_step` logic with the block and everything inside it. Conditions alone cannot be tested | 6 |
| Current, done, and failed block | `StepProgress` and the step-to-block map. A called flow highlights its **Run Sub-workflow** block | 6 |
| Log and failure image | Existing Logs page and `DiagnosticViewer`; the message links to the block | 6 |
| Breakpoints, step by step | Needs a new engine hook | Later |

"Done" means that the engine finished the step, as on Run today. It does not prove that the game reacted. States inside a repeat reset each round. At most 10 state updates per second go to the page.

Every live start keeps the current order: save, resolve references, confirm once per device and session, check again that the device is free, then start. Editing is locked during a run.

## 9. Dependencies, security, and performance

### Packages

| Package | Version seen | License | Windows x64 download | Unpacked |
| --- | --- | --- | --- | --- |
| `PySide6-Essentials` (present) | 6.12.0 | LGPL/GPL | 82.2 MB | 219 MB |
| `PySide6-Addons` (new; contains QtWebChannel) | 6.12.0 | LGPL/GPL | 40.5 MB | 105 MB |
| `PySide6-WebEngine` (new) | 6.12.1.140 | LGPL/GPL | 132.0 MB | 350 MB |
| `blockly` (development only, bundled) | 13.5.1 | Apache-2.0 | core script 650 kB, 182 kB with gzip | – |
| `typescript`, `esbuild` (development only) | 7.1.2, 0.28.2 | Apache-2.0, MIT | – | – |

- The new Qt packages add about 172 MB of download and 455 MB on disk. The unpacked WebEngine wheel includes debug resources that a later PyInstaller package could leave out.
- WebEngine pins the exact Addons version, which pins Essentials. All three must be updated together; 6.12.1.140 needs Qt packages 6.12.1, while `uv.lock` has 6.12.0. Python 3.15 is supported.
- The Windows ARM wheel of WebEngine is 0.1 MB, so it has no usable engine. ARM users keep the classic editor.
- During the beta the two packages are an optional extra, `uv sync --extra blocks`. Without them the app starts normally with the classic editor.

### Security

- The page loads from `slime-editor://app/`, a secure scheme registered before `QApplication`, and served from a fixed list of bundled files. The same handler serves thumbnails up to 96 px for known template IDs only. There is no `file://` access.
- Every other request, navigation, new window, download, and permission request is refused. Blockly's default media address is a public website, so `media` must point to the bundled copy.
- Content security policy: `default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'none'`. Blockly adds its own style element, which is why inline styles are allowed. Its core script contains no `eval` or `new Function`.
- The profile is off the record, so nothing is cached on disk. The Chromium sandbox stays on. Developer tools open only with an environment variable.
- Flow, Button, and Screen names are shown as text, never as HTML. No code generator of Blockly is bundled.

### Performance gates

These are proposed limits, not measurements. Phase 0 records the current values on the same Windows PC first.

| Metric | Gate |
| --- | --- |
| App start with the classic editor | No more than 100 ms slower than now |
| First open of the block editor | 2.5 s or less |
| Extra memory, all processes, 50-block flow | 350 MB or less |
| Dragging in a 200-block flow | 95% of frames under 33 ms |
| `changed` to `accepted`, 200 blocks | 50 ms or less |
| Image check times during a run (`Image checks` in Logs) | No more than 5% slower than with the classic editor |

## 10. Files

```text
editor/                            new: TypeScript source
  package.json, package-lock.json, tsconfig.json
  src/main.ts, blocks.ts, toolbox.ts, tree.ts, bridge.ts, renderer.ts, theme.css
src/slime_automation/
  app.py                           register the scheme when the editor is chosen
  engine/block_document.py         new
  storage/editor_views.py          new
  storage/flows.py                 split save_flow so both editors share the write
  ui/run_session.py                new: moved from pages/flow_builder.py
  ui/flow_files.py                 new: import, export, and step names used by Run
  ui/widgets/screen_canvas.py      new: FitCropView moved
  ui/block_editor/                 new: page, bridge, web_view, inspector, screen_panel
    static/                        compiled editor and Blockly media
  ui/pages/run.py, main_window.py, pages/settings.py, pages/flow_builder.py
pyproject.toml, uv.lock            optional extra
docs, README.md, DESIGN.md, AGENTS.md
```

The compiled folder is named `static/` because `.gitignore` ignores `dist/`, `build/`, and `lib/`.

## 11. Migration, backup, and rollback

- **No bulk migration.** Opening a flow builds its blocks in memory. The file changes only on **Save flow**. Bundled flows stay read-only.
- **Check on open.** The converter writes the document back and compares it with the source. If they differ, the flow opens read-only with the reason and **Open in the classic editor**.
- **Actions that no list offers** (`detect`, and values that only JSON could set) still get a block and keep their fields. Files that fail validation stay disabled in the flow list, as now.
- **Backup.** Before the block editor first saves a flow, it copies the file to `.slime-automation/backups/<flow_id>-<hash>.json`. It is never overwritten. Images replaced later are not in this copy; **Export** makes a full one.
- **Rollback.** Choose the classic editor in Settings and restart. It reads the same files. To undo content, restore the backup.
- **Deleting the classic editor** is a separate decision after Phase 8.

## 12. Phases

The requested order changes in three places. The converter comes before custom blocks, because it defines the data that the blocks edit. Extracting the run session comes first, because Run depends on the old page. Migration needs no phase of its own, because both editors read the same files; its safety checks are part of Phase 4.

```text
P0 trial ───────────┐
P1 shared parts ────┼──────────────► P6 run and debug ─┐
P2 converter ───────┴► P3 shell ► P4 blocks and save ──┼► P7 parity ► P8 polish ► default
                                          └► P5 images ┘
```

P0, P1, and P2 are independent and start from `main`. Approve P3 only after P0 passes. **MVP: P1–P6. Parity: P7. Later: section 15.** Phases 3–8 change interaction, so each waits for a Windows trial before the next one is merged.

Every phase ends with: the existing suite and `ruff` pass, docs match, and the listed checks are recorded with their output.

### P0. Trial (throwaway branch)

Files: none kept.

- [ ] Record the baseline of every metric in section 9 on the Windows PC.
- [ ] Show Blockly with five blocks in a web view inside the real frameless window, offline, from the custom scheme.
- [ ] Check on Windows 11: window resize at the edges beside the web view, rounded corners after the view first appears, minimize and restore, 100/150/200% scaling, notifications over the web view, Ctrl+Z and Delete focus, Thai text input.
- [ ] Measure start time, memory, and frame times.
- [ ] One customer builds a three-step flow in the trial and in the current editor.

**Accept:** all gates hold or have an agreed new limit, no window defect remains without a fix, and the customer prefers the blocks. **Otherwise stop**, and use the findings to improve the native list.

### P1. Shared parts (no visible change)

Files: `ui/run_session.py`, `ui/flow_files.py`, `ui/widgets/screen_canvas.py`, `ui/pages/flow_builder.py`, `ui/pages/run.py`, `ui/main_window.py`.

- [ ] Move the worker, confirmation, diagnostics, and progress into `RunSession`; add `pause` and `resume`.
- [ ] Move the file operations that Run uses into `FlowFiles`, and `FitCropView` into its own file.
- [ ] Point Run and Build Flow at them, and remove the old members.

**Accept:** Run no longer refers to `FlowBuilderPage`; start, stop, failure image, and import and export behave as before on Windows; time to open Build Flow has not increased by more than 5%.

### P2. Converter and view file (no UI)

Files: `engine/block_document.py`, `storage/editor_views.py`, `storage/flows.py`.

- [ ] Implement section 4 and the rules of section 6.
- [ ] Split `save_flow` so that the template and workflow writes accept either editor's data.

**Accept:** the invariant holds for all bundled flows, the user's exported flows, and generated workflows that cover all 13 actions, every optional field, and five levels of nesting; saved results open in the classic editor; a failed save leaves the old file and images unchanged; 200 blocks convert in 20 ms or less.

### P3. Editor shell (read-only)

Needs P0 and P2. Files: `editor/`, `ui/block_editor/` (page, bridge, web view), `app.py`, `main_window.py`, `settings.py`, `pyproject.toml`, `uv.lock`.

- [ ] Add the optional extra, the setting **Build Flow editor: Classic / Blocks (beta)**, and the fallback to classic.
- [ ] Open any saved flow as blocks, with zoom, pan, fit, collapse, both themes, and the loading and error states.
- [ ] Block every request outside the scheme, and recover from a stopped web process.

**Accept:** all bundled flows open offline; a request to an outside address is refused and logged; malformed, oversized, and unknown messages are refused and the app keeps running; killing the web process recovers the flow; without the extra, the app starts in classic.

### P4. Blocks and save

Needs P3. Files: `editor/src/`, `bridge.py`, page.

- [ ] Add all blocks of section 5 with snapping rules, inline values, disable, duplicate, copy and paste, undo and redo, and search.
- [ ] Show problems on blocks. Save, back up, check on open, and keep parked blocks.
- [ ] Choose targets from a list of saved Buttons, Screens, and flows.

**Accept:** a flow with every block saves, reopens the same, and runs from Run; each move in the table of section 6 gives the stated times; 100 random edits followed by 100 undos return the first tree; a file changed by another program is not overwritten; leaving with changes asks first.

### P5. Inspector, Screens, and images

Needs P4. Files: `inspector.py`, `screen_panel.py`, `screen_canvas.py`.

- [ ] Inspector for every block, with **Advanced settings** for threshold, screen check, next screen, and times.
- [ ] **Screen** view: capture, open, normalize, recognize the Screen, draw, move, resize, rename, and delete Buttons, set the marker, and draw a swipe.
- [ ] Suggest the saved Button when a drawn area covers the same place on that Screen.
- [ ] Undo of a deleted Button restores it, as now.

**Accept:** a new flow can be made from an empty library without leaving Build Flow; using one Button in two flows makes one image file; moving a Button updates both; another resolution is refused with the current message; no screenshot is sent over the bridge.

### P6. Run and debug

Needs P1 and P4. Files: page, `bridge.py`, `editor/src/`, `run_session.py`.

- [ ] Add everything marked phase 6 in section 8.

**Accept (Windows and BlueStacks):** confirmation appears once per device and session, and Cancel sends no input; Stop and Pause work during a wait, a repeat, and a called flow; no input is sent while paused; the failed block is highlighted and its image opens; a disconnected device stops the run; the image check gate holds.

### P7. Parity

Needs P5 and P6.

- [ ] Add duplicate, rename, delete, combine, import, export, JSON editing, redo, flow settings, and **From another flow**, using the shared parts and existing dialogs.
- [ ] Compare every item in the Flow Builder section of `docs/workflows.md` and record it as present, replaced, or dropped with approval.

**Accept:** no open item in that list, and the user has built and run their real flows on Windows for an agreed trial time without the classic editor.

### P8. Polish and default

Needs P7.

- [ ] Fix what the trial found, check keyboard use and contrast in both themes, and meet all gates again.
- [ ] Make WebEngine a normal dependency and Blocks the default. Keep Classic in Settings.

**Accept:** every gate holds on the user's PC, and switching to Classic and back loses nothing.

## 13. Testing strategy

The user decided not to add automated tests, so this plan adds none without approval.

- **Every phase:** run the existing suite (626 passing tests at the last run) and `ruff`. Tests that only move with extracted code need approval to change their imports.
- **Scripts that are not committed:** round-trip and random-edit checks (P2, P4), bridge message checks (P3), and a fake ADB device for runs (P6).
- **Windows by the user:** a short numbered list per phase. macOS cannot prove window, scaling, or device behavior.
- **Recommended exception:** one small committed test for the round trip of section 4. A mistake there changes users' flows silently, and no one would see it in a manual trial.

## 14. Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| The converter changes a flow | Wrong taps | Invariant, check on open, backup, strict model before every write |
| WebEngine causes defects in the frameless window | Poor first impression | P0 on Windows before other web work |
| More memory beside BlueStacks | Slow PC | Gate in P0; the web view is created only when Build Flow opens |
| The web process stops | Lost edits | Python keeps the last accepted document |
| Page and Python disagree | Old version runs | Revisions, and a required answer before Save and Run |
| Two editors to maintain | Double work | Shared parts in P1; only fixes in Classic after P4; decide on removal after P8 |
| WebEngine is published separately from Qt | Blocked Qt updates or late security fixes | Pin and update the packages together; the page never loads outside content |
| Blockly breaking changes | Rework | Exact version, and no Blockly format in saved files |
| Packaging grows a lot | Large installer | Size is recorded in P0; PyInstaller stays its own later task |
| **Repeat Until** is taken for an endless loop | Unexpected stop | The limit is always visible on the block |

## 15. Later

Variables and operators, breakpoints and step-by-step runs, "not" and combined conditions, a wait for swipes, notes on blocks, a minimap, real normalized coordinates, and removal of the classic editor. The first three need engine design and their own approval.

## 16. Questions that need approval

1. **Dependency:** is about 172 MB more download and 455 MB more disk space acceptable for your users?
2. **Trial first:** may P0 decide whether the project continues, including "stop and improve the native list"?
3. **Inspector:** is a native Qt inspector and screenshot area (D4) acceptable, with only the library and workspace in Blockly?
4. **Parked blocks:** may unconnected blocks be saved only in the view file, so that Export leaves them out?
5. **Test:** may one round-trip test be added, as an exception to "no new tests"?
6. **Classic editor:** may it be removed after P8 and your trial, or must it stay?

Recommended answers: yes, yes, yes, yes, yes, and remove it after the trial.
