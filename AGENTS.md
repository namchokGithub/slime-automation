# AGENTS

Shared instructions for AI coding agents working in this repository, regardless of the model or tool being used.

## AGENTS.md Maintenance

- On initialization, inspect the repository, README, dependency manifests, lockfiles, configuration files, and relevant documentation.
- Populate project-specific sections using verified information. Replace placeholders and omit categories that do not apply.
- Distinguish existing implementation from planned features. Never invent files, dependencies, commands, or policies.
- Keep project context concise and update it when relevant facts change, within the approved scope.
- Preserve shared rules and existing user-defined policies. Obtain explicit approval before changing behavioral, testing, or approval policies.
- Report unresolved information rather than guessing.

## Project Summary

- **Project:** Slime Automation
- **Purpose:** A planned local Windows desktop application for automating daily quests in SLIME: ISEKAI Memories on BlueStacks 5 using ADB and image matching.
- **Current state:** Desktop app with ADB device management, templates, workflow editing, Teach Mode, a dry-run Dashboard, Flow Builder (build flows from screenshots and run them live on the selected device), Logs, Settings, and a workflow engine API. No playable game workflow is bundled or verified.
- **Requirements and roadmap:** `Overview.md`.
- **Phase 0–1 plan:** `docs/superpowers/plans/2026-11-29-phase-0-1.md`.

## Planned Tech Stack

The following are requirements in `Overview.md`, not verified installed project dependencies: Python 3.15, PySide6 (Qt Widgets and QSS), OpenCV, NumPy, ADB, Pydantic, JSON, uv, Pytest, and Ruff. PySide6 Essentials, OpenCV, NumPy, Pydantic, Pytest, and Ruff are configured in the project. PyInstaller is planned for a later distribution phase. Target Windows 11 and BlueStacks 5.

## Commands

Run the app with `.venv\Scripts\python.exe -m slime_automation`, tests with `.venv\Scripts\python.exe -m pytest -q`, and lint with `.venv\Scripts\ruff.exe check .` on Windows after syncing dependencies.

- Use existing project scripts, tooling, package manager, and lockfile conventions.
- Respect project-specific testing and command restrictions.
- Do not deploy, publish, or run destructive commands without explicit approval, subject to the stricter Git Rules below.

## Project Structure

```text
slime-automation/
  AGENTS.md    # Shared agent instructions
  Overview.md  # Requirements, target architecture, and roadmap
  README.md    # Project overview
  LICENSE      # License
  .gitignore   # Ignored files
  pyproject.toml, uv.lock  # Dependencies and project configuration
  src/slime_automation/    # Desktop application shell
  tests/                   # Local tests
  docs/                    # Plan and architecture notes
```

The remaining application directories in `Overview.md` are proposed, not yet implemented. Create directories only as needed.

## Architecture Rules

- Follow existing architecture, naming conventions, and established project patterns.
- Maintain separation of concerns, clear module boundaries, and appropriate dependency direction.
- Keep business logic independent of presentation and infrastructure where appropriate.
- Prefer simple, maintainable solutions over unnecessary abstractions.
- Reuse existing components, modules, and utilities before creating new ones.
- Keep related functionality together and create directories only when needed.
- Avoid circular dependencies and unnecessary coupling.
- Preserve backward compatibility unless explicitly required otherwise.
- Obtain approval before introducing new architectural patterns or performing major refactoring.
- Document significant architectural decisions and their trade-offs.

### Project-Specific Rules

- Keep automation independent of the GUI; separate ADB, vision, workflow execution, and presentation.
- Target the explicitly selected device; validate workflow definitions and expected screen states before actions.
- Use QThread workers and signals for background GUI work, cooperative cancellation, and timeouts for external ADB commands.
- Do not hardcode device addresses, screen resolutions, or machine-specific paths. Use pathlib, type hints, and structured logging.
- Operate locally; do not modify game files or memory, manipulate network traffic, or bypass anti-cheat mechanisms.
- Work incrementally by phase; do not implement future phases prematurely.

## Working Conventions

- Inspect relevant code and documentation before proposing changes.
- Think independently, identify risks, and explain significant assumptions and trade-offs.
- Before making changes or executing an implementation plan, present the proposed scope and wait for explicit approval, even for small or cosmetic changes.
- Read-only inspection and analysis may be performed to prepare a recommendation.
- Once a scope is approved, proceed within that scope without requesting repeated approval.
- Ask before expanding scope or taking consequential actions not already approved, including destructive operations, dependency additions, and changes to external services or data outside the workspace.
- Ask for clarification when requirements, authority, access, or consequences are unclear. Do not force workarounds that change the requested outcome.
- Seek collaboration when it materially improves confidence.
- Prefer evidence and verification over assumptions. Acknowledge mistakes concisely and focus on resolving them.

## Scope Control

- Implement only what is required by the approved task.
- Prefer the smallest change that fully solves the problem, without sacrificing correctness or maintainability.
- Address root causes rather than hiding symptoms.
- Avoid unrelated refactoring, formatting, speculative features, and unnecessary restructuring.
- Preserve existing functionality and unrelated user changes.
- Report unrelated issues separately instead of fixing them without approval.

## Dependency Rules

- Verify installed dependencies against project manifests and lockfiles before use. Do not assume planned dependencies are installed.
- Prefer native APIs or existing dependencies when equally effective.
- Prefer established, well-maintained libraries over complex custom implementations; do not minimize dependency count at the expense of quality.
- Evaluate new dependencies based on security, maintainability, performance, bundle size where relevant, compatibility, and development cost.
- Explain benefits and trade-offs and obtain approval before adding or installing new dependencies.

## Security &amp; Data Safety

- Never expose secrets, credentials, or sensitive data in code, logs, or responses.
- Do not hardcode credentials or bypass authentication and authorization checks.
- Validate untrusted input at appropriate boundaries.
- Do not access or modify production data without explicit approval.
- Avoid destructive operations and unsafe workarounds. Report security risks discovered during work.

## Agent &amp; Skill Usage

- Use relevant available skills when applicable; avoid loading unrelated skills unnecessarily.
- Follow project instructions and approved scope when applying skill workflows.
- Delegate independent tasks to subagents when beneficial; avoid unnecessary delegation for simple tasks.
- Give subagents clear scope, relevant context, and applicable project rules.
- Subagents may execute delegated work within the parent's approved scope without requesting separate approval. Escalate scope changes and unresolved risks to the parent.
- Verify subagent results before integrating changes. The parent agent is responsible for the final result.

## Testing &amp; Verification

- Follow the project-specific testing policy and command restrictions below.
- Run relevant permitted validation commands after implementation, such as linting, type checking, builds, and tests.
- Verify affected behavior and potential regressions where possible.
- Do not weaken or remove tests merely to make changes pass.
- Never claim successful verification without evidence. Report failed, skipped, or unavailable checks with reasons.

### Project Testing Policy

Overview.md calls for tests of new or modified functionality and targeted test runs during development. Until explicitly approved, the policy below still applies to adding or updating automated tests.

Until a testing policy is established, ask before adding or updating automated tests or running tests that may affect external systems or data. Use safe, permitted local validation where available.

## Documentation &amp; Progress Tracking

- Keep affected documentation consistent with implementation when behavior, interfaces, architecture, or configuration changes.
- Follow existing progress tracking and completion-log conventions, if applicable.
- Do not create unnecessary documentation files or invent progress tracking requirements.

### Project Documentation Policy

Update documentation when architecture or behavior changes. Use structured logging; avoid print statements. No additional progress-tracking convention has been established.

## Git Rules

- Preserve existing staged, unstaged, and untracked user changes. Do not stage unrelated changes.
- Never run `git commit` unless explicitly requested.
- Never run `git push` (including branches, tags, and force pushes) or create remote releases. Provide the exact command or instructions for the user instead.
- Do not rewrite Git history or perform destructive Git operations without explicit approval.
- Never add AI or agent attribution to commits, tags, pull requests, or release notes (including `Co-Authored-By` trailers or generated-by notices).

### Commit Message

- Use Conventional Commits: `<type>(<scope>): <summary>` (omit scope when not identifiable).
- Include a ticket reference when applicable, following the project's convention. Do not invent ticket references.
- Keep the subject line within 100 characters.
- Describe the actual purpose and impact of the change, not incidental syntax or whitespace noise. Use an appropriate type for intentionally formatting-only changes.
- When asked to generate a message for an upcoming commit, inspect Git status first. If staged changes exist, use only staged changes; otherwise inspect relevant unstaged changes and new files. Never mix staged and unstaged changes for a staged commit message.
- When suggesting a message at task completion, describe only changes made for the current task, excluding unrelated user changes, regardless of staging state.

Example: `fix(sync): preserve local drafts until remote writes succeed`

## Task Completion

After completing an implementation task:

- Summarize what changed and list important files affected.
- Report verification results, including failed or skipped checks and reasons.
- Mention unresolved issues, limitations, follow-up work, and significant assumptions or decisions.
- Suggest one concise Git commit message when code or other repository changes were made, following Git Rules. Do not commit automatically.

Subagents spawned by Superpowers must report their results to the parent agent without suggesting a Git commit message. The parent agent is responsible for reviewing the combined changes and providing the final summary, verification results, and suggested commit message.
