"""Save Flow Builder drafts through the workflow and template stores."""

import logging
import uuid
from contextlib import suppress
from pathlib import Path

from slime_automation.engine.flow_builder import (
    SCREEN_THRESHOLD,
    FlowDraft,
    VisualStep,
    is_builder_template,
    locked_templates,
    replace_refs,
    required_templates,
    shared_templates,
    step_templates,
    template_refs,
    to_workflow_data,
    workflow_refs,
)
from slime_automation.engine.models import Workflow
from slime_automation.storage.templates import Template, TemplateError, TemplateStore
from slime_automation.storage.workflows import (
    WorkflowEntry,
    WorkflowStore,
    WorkflowStoreError,
)

logger = logging.getLogger("slime_automation.flows")


class FlowSaveError(ValueError):
    """A flow cannot be saved; nothing that was created in the attempt remains."""


class FlowPartialSave(FlowSaveError):
    """The workflow was saved, but some template images could not be updated."""

    def __init__(self, message: str, entry: WorkflowEntry) -> None:
        super().__init__(message)
        self.entry = entry


def _thresholds(draft: FlowDraft) -> dict[str, float]:
    result = {}
    for item in draft.items:
        if isinstance(item, VisualStep):
            for role, name in step_templates(draft.flow_id, item).items():
                result[name] = (
                    item.threshold
                    if role == "target" or item.kind in ("condition", "retry", "wait_image")
                    else SCREEN_THRESHOLD
                )
    return result


def save_flow(
    draft: FlowDraft,
    images: dict[str, bytes],
    workflows: WorkflowStore,
    templates: TemplateStore,
    path: Path | None = None,
    expected: bytes | None = None,
) -> WorkflowEntry:
    """Write new crops, then the workflow, then replaced crops, then clean up.

    `images` holds PNG bytes for new or replaced crops only, keyed by template name.
    """
    try:
        data = to_workflow_data(draft)
    except ValueError as exc:
        raise FlowSaveError(str(exc)) from exc
    # Images of nested steps are only listed here while they are new.
    required = required_templates(draft) | (locked_templates(draft) & images.keys())
    thresholds = _thresholds(draft)
    try:
        records = templates.list()
    except OSError as exc:
        raise FlowSaveError(f"Cannot read templates: {exc}") from exc
    own = {
        t.ref: t
        for t in records
        if not t.key
        and t.category == draft.flow_id
        and is_builder_template(draft.flow_id, t.name)
    }
    for name in sorted(required):
        folded = name.casefold()
        if any(t.ref.casefold() == folded and t.ref not in own for t in records):
            raise FlowSaveError(f"Template name {name} is used outside this flow.")
        if name not in images and name not in own:
            raise FlowSaveError(f"Missing image for {name}.")
    created = []
    try:
        for name in sorted(required & images.keys() - own.keys()):
            created.append(
                templates.create(
                    images[name],
                    name,
                    draft.flow_id,
                    thresholds.get(name, SCREEN_THRESHOLD),
                )
            )
        if path is None:
            entry = workflows.create(data)
        else:
            if expected is None:
                raise FlowSaveError("The original workflow content is required.")
            entry = workflows.update(path, data, expected)
    except (FlowSaveError, TemplateError, WorkflowStoreError, OSError) as exc:
        for record in created:
            with suppress(TemplateError, OSError):
                templates.delete(record.id)
        logger.warning("Flow %s was not saved: %s", draft.flow_id, exc)
        raise FlowSaveError(str(exc)) from exc
    problems = []
    for name in sorted(required & images.keys() & own.keys()):
        try:
            templates.replace_image(own[name].id, images[name])
            templates.update(
                own[name].id,
                name,
                draft.flow_id,
                thresholds.get(name, SCREEN_THRESHOLD),
            )
        except (TemplateError, OSError) as exc:
            problems.append(f"{name}: {exc}")
    keep = required | shared_templates(draft) | locked_templates(draft)
    for name, record in own.items():
        if name not in keep:
            try:
                templates.delete(record.id)
            except (TemplateError, OSError) as exc:
                problems.append(f"{name}: {exc}")
    if problems:
        logger.warning(
            "Flow %s saved with template problems: %s", draft.flow_id, problems
        )
        raise FlowPartialSave(
            "Flow saved, but some template images could not be updated: "
            + "; ".join(problems),
            entry,
        )
    logger.info("Flow %s saved with %d template(s).", draft.flow_id, len(required))
    return entry


def _own_images(flow_id: str, templates: TemplateStore) -> dict[str, Template]:
    return {
        t.name: t
        for t in templates.list()
        if not t.key and t.category == flow_id and is_builder_template(flow_id, t.name)
    }


def duplicate_flow(
    source: Workflow,
    flow_id: str,
    name: str,
    workflows: WorkflowStore,
    templates: TemplateStore,
) -> WorkflowEntry:
    """Copy a saved flow and the images that belong to it."""
    data = source.model_dump(mode="json")
    created = []
    try:
        images = _own_images(source.id, templates)
        copies = {
            ref: flow_id + ref[len(source.id) :]
            for ref in template_refs(data["steps"])
            if ref in images
        }
        taken = {t.ref.casefold() for t in templates.list()}
        for old, new in sorted(copies.items()):
            if new.casefold() in taken:
                raise FlowSaveError(f"Template name {new} is already used.")
            image = images[old]
            created.append(
                templates.create(
                    image.path.read_bytes(), new, flow_id, image.threshold
                )
            )
        data |= {"id": flow_id, "name": name}
        data["steps"] = replace_refs(data["steps"], copies, {})
        return workflows.create(data)
    except (FlowSaveError, TemplateError, WorkflowStoreError, OSError) as exc:
        for record in created:
            with suppress(TemplateError, OSError):
                templates.delete(record.id)
        raise FlowSaveError(str(exc)) from exc


def delete_flow(
    entry: WorkflowEntry,
    expected: bytes,
    workflows: WorkflowStore,
    templates: TemplateStore,
) -> None:
    """Delete a flow and its images, unless another flow runs it."""
    flow_id = entry.workflow.id
    try:
        others = [
            (e.workflow.name, e.workflow.model_dump(mode="json")["steps"])
            for e in workflows.list()
            if e.workflow and e.path != entry.path
        ]
        callers = [name for name, steps in others if flow_id in workflow_refs(steps)]
        if callers:
            raise FlowSaveError(f"This flow is run by: {', '.join(callers)}.")
        workflows.delete(entry.path, expected)
    except (WorkflowStoreError, OSError) as exc:
        raise FlowSaveError(str(exc)) from exc
    # Copies made before Duplicate also copied images can still use these.
    used = {ref for _, steps in others for ref in template_refs(steps)}
    try:
        for name, record in _own_images(flow_id, templates).items():
            if name not in used:
                templates.delete(record.id)
    except (TemplateError, OSError) as exc:
        logger.warning("Images of deleted flow %s remain: %s", flow_id, exc)
    logger.info("Flow %s deleted.", flow_id)


def write_temp_templates(images: dict[str, bytes], directory: Path) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    try:
        for name, data in images.items():
            path = directory / f"{uuid.uuid4().hex}.png"
            path.write_bytes(data)
            paths[name] = path
    except OSError:
        remove_temp_templates(paths)
        raise
    return paths


def remove_temp_templates(paths: dict[str, Path]) -> None:
    for path in paths.values():
        with suppress(OSError):
            path.unlink(missing_ok=True)
