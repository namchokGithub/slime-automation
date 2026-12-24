"""Move a flow between computers as one ZIP file with everything it needs.

The archive holds the flow, every flow it runs, their images, and the Screens of the
Buttons they use, in the same file formats as the local stores. Import never changes
local data: anything that differs from the local version is added as a copy.
"""

import json
import logging
import re
import tempfile
import uuid
import zipfile
import zlib
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from slime_automation.engine.dryrun import DryRunError, prepare_dry_run
from slime_automation.engine.flow_builder import (
    box_center,
    is_builder_template,
    replace_refs,
    template_refs,
    validate_box,
    workflow_refs,
)
from slime_automation.engine.models import Workflow
from slime_automation.storage.screens import Screen, ScreenError, ScreenStore
from slime_automation.storage.templates import Template, TemplateError, TemplateStore
from slime_automation.storage.workflows import (
    WorkflowEntry,
    WorkflowStore,
    WorkflowStoreError,
)

logger = logging.getLogger("slime_automation.bundles")

MANIFEST = "bundle.json"
FORMAT, VERSION = "slime-automation-flow", 1
MAX_FILES = 5000
MAX_BYTES = 256_000_000
# Generated names only, so an archive cannot choose where its files are written.
_ENTRY = re.compile(
    r"workflows/\d{1,4}\.json|(screens|templates)/[0-9a-f]{32}\.(json|png)"
)


class BundleError(ValueError):
    """A flow file cannot be written, read, or imported."""


@dataclass(frozen=True)
class ImportedFlow:
    entry: WorkflowEntry
    already_here: bool = False


def _steps(flow: Workflow) -> list[dict]:
    return flow.model_dump(mode="json")["steps"]


def _flows(workflows: WorkflowStore) -> dict[str, WorkflowEntry]:
    return {e.workflow.id: e for e in workflows.list() if e.workflow}


def _unique(wanted: str, taken: Iterable[str], pattern: str, limit: int) -> str:
    """`wanted`, or its first numbered variant that is not taken."""
    folded = {name.casefold() for name in taken}
    result, number = wanted, 2
    while result.casefold() in folded:
        suffix = pattern.format(number)
        result = wanted[: limit - len(suffix)] + suffix
        number += 1
    return result


# ----- export -------------------------------------------------------------------


def export_bundle(
    root: Workflow,
    destination: Path,
    workflows: WorkflowStore,
    templates: TemplateStore,
    screens: ScreenStore,
) -> None:
    temporary = destination.with_name(f".{uuid.uuid4().hex}.tmp")
    try:
        records = templates.list()
        flows = {key: entry.workflow for key, entry in _flows(workflows).items()}
        paths, children = prepare_dry_run(root, flows, records)
        used = set(paths.values())
        screen_ids = {t.screen for t in records if t.key and t.path in used}
        # All Buttons of a Screen go with it: they identify the Screen.
        images = [t for t in records if t.path in used or t.screen in screen_ids]
        files = [("templates", t.path) for t in images]
        files += [("screens", screens.get(i).path) for i in sorted(screen_ids)]
        with zipfile.ZipFile(temporary, "x", zipfile.ZIP_DEFLATED) as archive:
            manifest = {"format": FORMAT, "version": VERSION, "flow": root.id}
            archive.writestr(MANIFEST, json.dumps(manifest))
            for number, flow in enumerate([root, *children.values()]):
                archive.writestr(
                    f"workflows/{number}.json", flow.model_dump_json(indent=2)
                )
            for folder, image in files:
                for path in (image, image.with_suffix(".json")):
                    archive.write(path, f"{folder}/{path.name}")
        temporary.replace(destination)
    except (DryRunError, ScreenError, OSError) as exc:
        raise BundleError(str(exc)) from exc
    finally:
        temporary.unlink(missing_ok=True)
    logger.info("Flow %s exported with %d image(s).", root.id, len(images))


# ----- import -------------------------------------------------------------------


@dataclass
class _Contents:
    root: Workflow
    flows: list[Workflow]  # a flow comes after the flows it runs
    records: list[Template]
    screens: list[Screen]


def _unpack(source: Path, directory: Path) -> str:
    """Write the known entries to `directory`; return the exported flow's ID."""
    with zipfile.ZipFile(source) as archive:
        entries = archive.infolist()
        if (
            len(entries) > MAX_FILES
            or sum(entry.file_size for entry in entries) > MAX_BYTES
        ):
            raise BundleError("The file is too large.")
        raw = json.loads(archive.read(MANIFEST))
        if raw["format"] != FORMAT:
            raise BundleError("This is not an exported flow.")
        if raw["version"] != VERSION:
            raise BundleError("This file needs a newer version of the app.")
        for entry in entries:
            if _ENTRY.fullmatch(entry.filename):
                path = directory / entry.filename
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(archive.read(entry))
        return raw["flow"]


def _read(source: Path, directory: Path) -> _Contents:
    """Unpack and check an archive with the same rules as the local stores."""
    try:
        root_id = _unpack(source, directory)
    except BundleError:
        raise
    except (
        zipfile.BadZipFile,
        zlib.error,
        OSError,
        EOFError,
        RuntimeError,  # encrypted, or an unsupported compression method
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        raise BundleError("The file is damaged or is not an exported flow.") from exc
    flows: dict[str, Workflow] = {}
    for entry in WorkflowStore(directory / "workflows", directory / "none").list():
        if entry.workflow is None:
            raise BundleError(entry.error)
        flows[entry.workflow.id] = entry.workflow
    if root_id not in flows:
        raise BundleError("The file does not contain its flow.")
    root = flows[root_id]
    records = TemplateStore(directory / "templates").list()
    screens = {s.id: s for s in ScreenStore(directory / "screens").list()}
    try:
        _, children = prepare_dry_run(root, flows, records)
        for button in (t for t in records if t.key):
            if button.screen not in screens or button.key != f"btn_{button.id[:12]}":
                raise BundleError(f"The Screen of '{button.label}' is missing.")
            validate_box(button.rect, screens[button.screen].resolution)
    except BundleError:
        raise
    except ValueError as exc:
        raise BundleError(str(exc)) from exc
    ordered: list[Workflow] = []

    def visit(flow: Workflow) -> None:
        for child in sorted(workflow_refs(_steps(flow))):
            visit(children[child])
        if flow not in ordered:
            ordered.append(flow)

    visit(root)
    return _Contents(root, ordered, records, list(screens.values()))


class _Import:
    """Add the contents of one archive, and remember how to undo it."""

    def __init__(
        self,
        contents: _Contents,
        workflows: WorkflowStore,
        templates: TemplateStore,
        screens: ScreenStore,
    ) -> None:
        self.contents = contents
        self.workflows = workflows
        self.templates = templates
        self.screens = screens
        self.refs: dict[str, str] = {}  # template references that change
        self.undo: list[Callable[[], None]] = []

    def run(self) -> ImportedFlow:
        try:
            for screen in self.contents.screens:
                self._add_screen(screen)
            return self._add_flows()
        except (TemplateError, ScreenError, WorkflowStoreError, OSError) as exc:
            for action in reversed(self.undo):
                with suppress(TemplateError, ScreenError, OSError):
                    action()
            raise BundleError(f"Nothing was imported: {exc}") from exc

    def _create_template(self, image: bytes, *args, **kwargs) -> Template:
        record = self.templates.create(image, *args, **kwargs)
        self.undo.append(lambda: self.templates.delete(record.id))
        return record

    def _can_share(
        self, local: Screen | None, screen: Screen, buttons: list[Template]
    ) -> bool:
        """Whether the archive's Buttons agree with the ones that are here."""
        if local is not None and local.resolution != screen.resolution:
            return False
        records = {t.id: t for t in self.templates.list()}
        for button in buttons:
            same = records.get(button.id)
            if same is not None:
                if (
                    same.screen != screen.id
                    or same.rect != button.rect
                    or same.path.read_bytes() != button.path.read_bytes()
                ):
                    return False
            elif any(
                other.screen == screen.id
                and (
                    other.name.casefold() == button.name.casefold()
                    or box_center(*other.rect) == box_center(*button.rect)
                )
                for other in records.values()
            ):
                return False
        return True

    def _add_screen(self, screen: Screen) -> None:
        buttons = [t for t in self.contents.records if t.screen == screen.id]
        existing = self.screens.list()
        local = next((s for s in existing if s.id == screen.id), None)
        share = self._can_share(local, screen, buttons)
        target = local if share else None
        if target is None:
            target = self.screens.create(
                screen.path.read_bytes(),
                _unique(screen.name, (s.name for s in existing), " ({})", 120),
                identifier=screen.id if share else None,
            )
            created = target.id
            self.undo.append(lambda: self.screens.delete(created))
        here = {t.id for t in self.templates.list()}
        for button in buttons:
            if share and button.id in here:
                continue
            added = self._create_template(
                button.path.read_bytes(),
                button.name,
                target.name,
                button.threshold,
                screen=target.id,
                rect=button.rect,
                identifier=button.id if share else None,
            )
            if added.key != button.key:
                self.refs[button.key] = added.key
        if target is not local and screen.marker:
            marker = self.refs.get(screen.marker, screen.marker)
            self.screens.update(target.id, marker=marker)

    def _add_flows(self) -> ImportedFlow:
        local = _flows(self.workflows)
        images = {t.name.casefold(): t for t in self.contents.records if not t.key}
        ids = self._choose_ids(local, images)
        root = self.contents.root
        if ids[root.id] is None:
            return ImportedFlow(local[root.id], already_here=True)
        self._add_images(images, ids)
        changed = {old: new for old, new in ids.items() if new is not None}
        entry = None
        for flow in self.contents.flows:
            new = changed.get(flow.id)
            if new is None:
                continue
            data = flow.model_dump(mode="json")
            data["steps"] = replace_refs(data["steps"], self.refs, changed)
            if new != flow.id:
                data["id"] = new
                names = [e.workflow.name for e in local.values()]
                data["name"] = _unique(flow.name, names, " ({})", 120)
            entry = self.workflows.create(data)
            self.undo.append(entry.path.unlink)
        return ImportedFlow(entry)  # the root flow is last

    def _choose_ids(
        self, local: dict[str, WorkflowEntry], images: dict[str, Template]
    ) -> dict[str, str | None]:
        """The new ID of each flow, or None when the same flow is already here."""
        records = {t.ref: t for t in self.templates.list()}

        def same_image(ref: str) -> bool:
            if ref in self.refs:
                return False
            image = images.get(ref.casefold())
            return image is None or (
                ref in records
                and records[ref].path.read_bytes() == image.path.read_bytes()
            )

        ids: dict[str, str | None] = {}
        taken = {*local, *(flow.id for flow in self.contents.flows)}
        for flow in self.contents.flows:
            steps = _steps(flow)
            if flow.id.casefold() not in {key.casefold() for key in local}:
                ids[flow.id] = flow.id
            elif (
                flow.id in local
                and local[flow.id].workflow == flow
                and all(ids[child] is None for child in workflow_refs(steps))
                and all(map(same_image, template_refs(steps)))
            ):
                ids[flow.id] = None
            else:
                ids[flow.id] = _unique(flow.id, taken, "_{}", 64)
                taken.add(ids[flow.id])
        return ids

    def _add_images(
        self, images: dict[str, Template], ids: dict[str, str | None]
    ) -> None:
        added: dict[str, str] = {}
        for flow in self.contents.flows:
            if ids[flow.id] is None:
                continue
            for ref in sorted(template_refs(_steps(flow))):
                image = images.get(ref.casefold())
                if image is None:
                    continue  # a Button
                if ref.casefold() not in added:
                    added[ref.casefold()] = self._add_image(image, ids)
                if added[ref.casefold()] != ref:
                    self.refs[ref] = added[ref.casefold()]

    def _add_image(self, image: Template, ids: dict[str, str | None]) -> str:
        name, category = image.name, image.category
        for old, new in ids.items():
            if new is not None and is_builder_template(old, name):
                name, category = new + name[len(old) :], new
                break
        data = image.path.read_bytes()
        records = {t.ref.casefold(): t for t in self.templates.list()}
        same = records.get(name.casefold())
        if same is not None and same.path.read_bytes() == data:
            return same.ref
        name = _unique(name, records, "_{}", 80)
        return self._create_template(data, name, category, image.threshold).ref


def import_bundle(
    source: Path,
    workflows: WorkflowStore,
    templates: TemplateStore,
    screens: ScreenStore,
) -> ImportedFlow:
    with tempfile.TemporaryDirectory() as directory:
        contents = _read(source, Path(directory))
        result = _Import(contents, workflows, templates, screens).run()
    logger.info("Flow %s imported.", result.entry.workflow.id)
    return result
