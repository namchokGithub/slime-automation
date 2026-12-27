# Predator Battle: observation prototypes

These are separate read-only observations for the manual screen collection stage. They are not a playable quest workflow: they contain `detect` steps only, never tap or swipe, and do not transition screens. Run an observation only while the corresponding screen is visible. The screenshots observed in this session are not included in the repository; create your own PNG templates in Library.

| Observation | Required saved template name(s) | Candidate image to collect |
| --- | --- | --- |
| `daily_home` | `daily` | Daily clock icon on the quest home screen, excluding changing timer and notification. |
| `daily_menu` | `daily_menu` | A stable part of the Daily menu that contains the Predator Battle card. |
| `quest_selection` | `quest_selection` | A distinctive, stable part of the Predator quest-selection screen. |
| `team_selection` | `team_selection` | A distinctive part of the troop-selection screen, separate from result screens. |
| `battle` | `in_battle` | A stable battle UI marker, checked against several frames and animations. |
| `rating` | `predator_rating` | The Predator Rating heading. |
| `result_available` | `battle_result`, `retry_available` | A distinctive result-screen marker and the Retry/Left state with attempts remaining. |
| `result_exhausted` | `battle_result`, `retry_exhausted` | The same result-screen marker and the Retry/Left ×0 state. |
| `team_result` | `team_result` | A distinctive team-result marker; Next alone is shared with other screens. |

Names must match exactly (case-insensitive), be unique, and contain no extra spaces. The `daily_home` observation uses threshold `0.75`, previously verified once with the saved Daily template; other JSON files use an uncalibrated threshold of `0.80`. These values are independent of thresholds saved in the template library. Avoid timer text, character art, variable counts and notifications when selecting stable markers. Retry markers necessarily include the relevant count/status; collect both states and test for false positives against each other and unrelated screens. Do not rely on these observations to decide actual retries until that comparison passes. If both markers match or the screen is unknown, live execution must stop; the separate prototypes do not themselves compare mutual exclusivity.

From the repository root, after capturing a template on the appropriate screen, select the device serial explicitly and supply the actual ADB path:

```powershell
.\.venv\Scripts\python.exe -m slime_automation.engine.observe rating --serial "<selected-device-serial>" --adb "<path-to-adb.exe>"
```

Replace `rating` with an observation from the table. The command returns JSON `status: detected` only if all required markers match. A missing/duplicate template, offline device, invalid workflow, unmatched marker or other error returns a nonzero exit code. The command always requests `dry_run=True`, and rejects workflow files containing actions other than `detect`. It can take several seconds per marker because multiscale matching is enabled. It does not save screenshots, and does not send game input.

## Read-only retry check

Select an online device on **Connect** and choose **Check retry state (read-only)** on **Tools > Dry run & retry check**. It requires uniquely named `battle_result`, `retry_available`, and `retry_exhausted` templates. All markers are checked against one captured screenshot at threshold `0.80`, using the multiscale preference in Settings. The check reports available or exhausted only when the result-screen marker and exactly one retry-state marker match; it reports ambiguous if both match and unknown if neither matches or the result screen is not found. Missing, duplicate, unreadable, or invalid templates fail without sending input. The check cannot infer semantic correctness of templates, and is not connected to any action or live retry. Test both Retry states and unrelated screens before relying on this classification.

Until samples are available and checked, these are proposed markers, not verified identifiers for actual game states. No purchase, refill, Retry, or other game action is automated by these prototypes. All real transitions and safety decisions remain future work.
