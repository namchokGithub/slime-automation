"""Local template records and PNG images."""

import json
import math
import os
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from slime_automation.storage.file_cache import FileCache
from slime_automation.vision.matching import MatchError, decode_png

_KEY = re.compile(r"btn_[0-9a-f]{12}")


class TemplateError(ValueError):
    """Template data or storage operation is invalid."""


@dataclass(frozen=True)
class Template:
    id: str
    name: str
    category: str
    threshold: float
    path: Path
    key: str | None = None
    screen: str | None = None
    rect: tuple[int, int, int, int] | None = None

    @property
    def ref(self) -> str:
        """How workflows refer to it. A Button's key stays the same when renamed."""
        return self.key or self.name

    @property
    def label(self) -> str:
        return f"{self.category} › {self.name}" if self.key else self.name


def describe_refs(text: str, records: Iterable[Template]) -> str:
    """Replace Button keys in a message with their readable labels."""
    labels = {t.key: t.label for t in records if t.key}
    return _KEY.sub(lambda match: labels.get(match.group(), match.group()), text)


class TemplateStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._cache: FileCache[Template] = FileCache()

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

    @staticmethod
    def _button_fields(template: Template, raw: dict) -> Template:
        if "key" not in raw:
            return template
        key, screen, rect = raw["key"], raw["screen"], tuple(raw["rect"])
        if (
            not _KEY.fullmatch(key)
            or not isinstance(screen, str)
            or len(rect) != 4
            or any(type(value) is not int or value < 0 for value in rect)
        ):
            raise TemplateError("Button data is invalid.")
        return replace(template, key=key, screen=screen, rect=rect)

    def _read(self, identifier: str) -> Template:
        metadata, image = self._paths(identifier)
        try:
            raw = json.loads(metadata.read_text(encoding="utf-8"))
            name, category, threshold = self._validate(
                raw["name"], raw["category"], float(raw["threshold"])
            )
            if not image.is_file():
                raise TemplateError("Template image is missing.")
            return self._button_fields(
                Template(identifier, name, category, threshold, image), raw
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise TemplateError("Could not read template metadata.") from exc

    def list(self) -> list[Template]:
        try:
            with os.scandir(self.directory) as found:
                files = {entry.name: entry for entry in found}
        except OSError:
            return []
        result, paths = [], []
        for name, entry in files.items():
            identifier, extension = os.path.splitext(name)
            if extension != ".json" or f"{identifier}.png" not in files:
                continue
            path = self.directory / name
            try:
                result.append(
                    self._cache.get(
                        path, entry.stat(), lambda i=identifier: self._read(i)
                    )
                )
            except (OSError, TemplateError):
                continue
            paths.append(path)
        self._cache.keep_only(paths)
        return sorted(result, key=lambda t: (t.category.casefold(), t.name.casefold()))

    def _write(self, template: Template) -> Template:
        name, category, threshold = self._validate(
            template.name, template.category, template.threshold
        )
        template = replace(template, name=name, category=category)
        identifier = template.id
        metadata, _ = self._paths(identifier)
        data = {"name": name, "category": category, "threshold": threshold}
        if template.key:
            data |= {
                "key": template.key,
                "screen": template.screen,
                "rect": list(template.rect),
            }
        temporary = self.directory / f".{identifier}.{uuid.uuid4().hex}.tmp"
        try:
            temporary.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            temporary.replace(metadata)
            self._cache.forget(metadata)
        finally:
            temporary.unlink(missing_ok=True)
        return template

    def create(
        self,
        image: bytes,
        name: str,
        category: str,
        threshold: float,
        *,
        screen: str | None = None,
        rect: tuple[int, int, int, int] | None = None,
        identifier: str | None = None,
    ) -> Template:
        """Save a template, or a Button when `screen` and `rect` are given.

        An import passes `identifier` to keep a Button's key.
        """
        self._validate(name, category, threshold)
        try:
            decode_png(image)
        except MatchError as exc:
            raise TemplateError(str(exc)) from exc
        identifier = identifier or uuid.uuid4().hex
        metadata, image_path = self._paths(identifier)
        if metadata.exists() or image_path.exists():
            raise TemplateError("This template already exists.")
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            image_path.write_bytes(image)
            template = Template(identifier, name, category, threshold, image_path)
            if screen is not None and rect is not None:
                template = replace(
                    template, key=f"btn_{identifier[:12]}", screen=screen, rect=rect
                )
            return self._write(template)
        except OSError as exc:
            image_path.unlink(missing_ok=True)
            metadata.unlink(missing_ok=True)
            raise TemplateError(f"Could not save template: {exc}") from exc

    def update(
        self,
        identifier: str,
        name: str,
        category: str,
        threshold: float,
        *,
        rect: tuple[int, int, int, int] | None = None,
    ) -> Template:
        current = self._read(identifier)
        try:
            return self._write(
                replace(
                    current,
                    name=name,
                    category=category,
                    threshold=threshold,
                    rect=rect or current.rect,
                )
            )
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
