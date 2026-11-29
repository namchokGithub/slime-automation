"""Local template records and PNG images."""

import json
import math
import uuid
from dataclasses import dataclass
from pathlib import Path

from slime_automation.vision.matching import MatchError, decode_png


class TemplateError(ValueError):
    """Template data or storage operation is invalid."""


@dataclass(frozen=True)
class Template:
    id: str
    name: str
    category: str
    threshold: float
    path: Path


class TemplateStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _paths(self, identifier: str) -> tuple[Path, Path]:
        try:
            if uuid.UUID(hex=identifier).hex != identifier:
                raise ValueError
        except (ValueError, AttributeError) as exc:
            raise TemplateError("Invalid template identifier.") from exc
        return (
            self.directory / f"{identifier}.json",
            self.directory / f"{identifier}.png",
        )

    @staticmethod
    def _validate(name: str, category: str, threshold: float) -> tuple[str, str, float]:
        if not isinstance(name, str) or not isinstance(category, str):
            raise TemplateError("Template name and category must be text.")
        name, category = name.strip(), category.strip()
        if (
            not name
            or len(name) > 120
            or len(category) > 120
            or not math.isfinite(threshold)
            or not 0 <= threshold <= 1
        ):
            raise TemplateError("Enter a name and a threshold between 0 and 1.")
        return name, category, threshold

    def _read(self, identifier: str) -> Template:
        metadata, image = self._paths(identifier)
        try:
            raw = json.loads(metadata.read_text(encoding="utf-8"))
            name, category, threshold = self._validate(
                raw["name"], raw["category"], float(raw["threshold"])
            )
            if not image.is_file():
                raise TemplateError("Template image is missing.")
            return Template(identifier, name, category, threshold, image)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise TemplateError("Could not read template metadata.") from exc

    def list(self) -> list[Template]:
        result = []
        for path in self.directory.glob("*.json"):
            try:
                result.append(self._read(path.stem))
            except TemplateError:
                continue
        return sorted(result, key=lambda t: (t.category.casefold(), t.name.casefold()))

    def _write(
        self, identifier: str, name: str, category: str, threshold: float
    ) -> Template:
        name, category, threshold = self._validate(name, category, threshold)
        metadata, image = self._paths(identifier)
        temporary = self.directory / f".{identifier}.{uuid.uuid4().hex}.tmp"
        try:
            temporary.write_text(
                json.dumps(
                    {"name": name, "category": category, "threshold": threshold},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            temporary.replace(metadata)
        finally:
            temporary.unlink(missing_ok=True)
        return Template(identifier, name, category, threshold, image)

    def create(
        self, image: bytes, name: str, category: str, threshold: float
    ) -> Template:
        self._validate(name, category, threshold)
        try:
            decode_png(image)
        except MatchError as exc:
            raise TemplateError(str(exc)) from exc
        identifier = uuid.uuid4().hex
        metadata, image_path = self._paths(identifier)
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            image_path.write_bytes(image)
            return self._write(identifier, name, category, threshold)
        except OSError as exc:
            image_path.unlink(missing_ok=True)
            metadata.unlink(missing_ok=True)
            raise TemplateError(f"Could not save template: {exc}") from exc

    def update(
        self, identifier: str, name: str, category: str, threshold: float
    ) -> Template:
        self._read(identifier)
        try:
            return self._write(identifier, name, category, threshold)
        except OSError as exc:
            raise TemplateError(f"Could not update template: {exc}") from exc

    def replace_image(self, identifier: str, image: bytes) -> None:
        self._read(identifier)
        try:
            decode_png(image)
        except MatchError as exc:
            raise TemplateError(str(exc)) from exc
        _, image_path = self._paths(identifier)
        temporary = self.directory / f".{identifier}.{uuid.uuid4().hex}.tmp"
        try:
            temporary.write_bytes(image)
            temporary.replace(image_path)
        except OSError as exc:
            raise TemplateError(f"Could not update image: {exc}") from exc
        finally:
            temporary.unlink(missing_ok=True)

    def delete(self, identifier: str) -> None:
        self._read(identifier)
        metadata, image = self._paths(identifier)
        try:
            metadata.unlink()
            image.unlink()
        except OSError as exc:
            raise TemplateError(f"Could not delete template: {exc}") from exc
