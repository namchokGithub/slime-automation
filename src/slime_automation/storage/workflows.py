"""Read and validate local workflow JSON files."""

from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from slime_automation.engine.models import Workflow


class WorkflowStoreError(ValueError):
    """A workflow file cannot be read, validated, or stored."""


@dataclass(frozen=True)
class WorkflowEntry:
    path: Path
    workflow: Workflow | None
    error: str = ""
    builtin: bool = False


class WorkflowStore:
    def __init__(self, directory: Path, builtin_directory: Path) -> None:
        self.directory = directory
        self.builtin_directory = builtin_directory

    @staticmethod
    def read(path: Path) -> Workflow:
        try:
            if path.stat().st_size > 2_000_000:
                raise WorkflowStoreError("Workflow file is too large (maximum 2 MB).")
            return Workflow.model_validate_json(path.read_bytes())
        except ValidationError as exc:
            problems = exc.errors(include_url=False, include_input=False)
            summary = "; ".join(
                f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}"
                for problem in problems[:5]
            )
            raise WorkflowStoreError(f"Invalid workflow: {summary}") from exc
        except OSError as exc:
            raise WorkflowStoreError(f"Cannot read workflow: {exc}") from exc

    def list(self) -> list[WorkflowEntry]:
        entries = []
        for folder, builtin in (
            (self.builtin_directory, True),
            (self.directory, False),
        ):
            for path in sorted(folder.rglob("*.json")):
                try:
                    entries.append(
                        WorkflowEntry(path, self.read(path), builtin=builtin)
                    )
                except WorkflowStoreError as exc:
                    entries.append(WorkflowEntry(path, None, str(exc), builtin))
        return entries

    def import_file(self, source: Path) -> WorkflowEntry:
        workflow = self.read(source)
        if any(
            entry.workflow and entry.workflow.id == workflow.id for entry in self.list()
        ):
            raise WorkflowStoreError(f"Workflow ID '{workflow.id}' already exists.")
        path = self.directory / f"{uuid4().hex}.json"
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as handle:
                handle.write(workflow.model_dump_json(indent=2) + "\n")
        except OSError as exc:
            raise WorkflowStoreError(f"Cannot import workflow: {exc}") from exc
        return WorkflowEntry(path, workflow)

    def _check_unique(self, workflow: Workflow, exclude: Path | None = None) -> None:
        if any(
            entry.workflow
            and entry.workflow.id == workflow.id
            and entry.path != exclude
            for entry in self.list()
        ):
            raise WorkflowStoreError(f"Workflow ID '{workflow.id}' already exists.")

    def _editable(self, path: Path, expected: bytes) -> None:
        if (
            path.parent.resolve() != self.directory.resolve()
            or path.suffix != ".json"
            or path.is_symlink()
        ):
            raise WorkflowStoreError("Only imported workflows can be edited.")
        try:
            if path.read_bytes() != expected:
                raise WorkflowStoreError(
                    "Workflow changed on disk; reload before saving."
                )
        except OSError as exc:
            raise WorkflowStoreError(f"Cannot read workflow: {exc}") from exc

    @staticmethod
    def _validate_data(data: dict) -> Workflow:
        try:
            return Workflow.model_validate(data)
        except ValidationError as exc:
            problems = exc.errors(include_url=False, include_input=False)
            summary = "; ".join(
                f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}"
                for problem in problems[:5]
            )
            raise WorkflowStoreError(f"Invalid workflow: {summary}") from exc

    def create(self, data: dict) -> WorkflowEntry:
        workflow = self._validate_data(data)
        self._check_unique(workflow)
        path = self.directory / f"{uuid4().hex}.json"
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as handle:
                handle.write(workflow.model_dump_json(indent=2) + "\n")
        except OSError as exc:
            raise WorkflowStoreError(f"Cannot create workflow: {exc}") from exc
        return WorkflowEntry(path, workflow)

    def update(self, path: Path, data: dict, expected: bytes) -> WorkflowEntry:
        self._editable(path, expected)
        workflow = self._validate_data(data)
        self._check_unique(workflow, path)
        temporary = self.directory / f".{uuid4().hex}.tmp"
        try:
            temporary.write_text(
                workflow.model_dump_json(indent=2) + "\n", encoding="utf-8"
            )
            self._editable(path, expected)
            temporary.replace(path)
        except OSError as exc:
            raise WorkflowStoreError(f"Cannot update workflow: {exc}") from exc
        finally:
            temporary.unlink(missing_ok=True)
        return WorkflowEntry(path, workflow)

    def delete(self, path: Path, expected: bytes) -> None:
        self._editable(path, expected)
        try:
            path.unlink()
        except OSError as exc:
            raise WorkflowStoreError(f"Cannot delete workflow: {exc}") from exc

    def export_file(self, source: Path, destination: Path) -> None:
        workflow = self.read(source)
        try:
            with destination.open("x", encoding="utf-8") as handle:
                handle.write(workflow.model_dump_json(indent=2) + "\n")
        except FileExistsError as exc:
            raise WorkflowStoreError(
                "Destination already exists. Choose a new filename."
            ) from exc
        except OSError as exc:
            raise WorkflowStoreError(f"Cannot export workflow: {exc}") from exc
