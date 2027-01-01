"""Saved device screenshots that Buttons are drawn on."""

import json
import os
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from slime_automation.storage.file_cache import FileCache
from slime_automation.vision.matching import MatchError, decode_png


class ScreenError(ValueError):
    """Screen data or a storage operation is invalid."""


@dataclass(frozen=True)
class Screen:
    id: str
    name: str
    resolution: tuple[int, int]
    marker: str | None
    path: Path


def _size(image: bytes) -> tuple[int, int]:
    try:
        height, width = decode_png(image).shape[:2]
    except MatchError as exc:
        raise ScreenError(str(exc)) from exc
    return width, height


class ScreenStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._cache: FileCache[Screen] = FileCache()

    def _paths(self, identifier: str) -> tuple[Path, Path]:
        try:
            if uuid.UUID(hex=identifier).hex != identifier:
                raise ValueError
        except (ValueError, AttributeError) as exc:
            raise ScreenError("Invalid Screen identifier.") from exc
        return (
            self.directory / f"{identifier}.json",
            self.directory / f"{identifier}.png",
        )

    def get(self, identifier: str) -> Screen:
        metadata, image = self._paths(identifier)
        try:
            raw = json.loads(metadata.read_text(encoding="utf-8"))
            width, height = raw["resolution"]
            name, marker = raw["name"], raw["marker"]
            if (
                not isinstance(name, str)
                or not (marker is None or isinstance(marker, str))
                or type(width) is not int
                or type(height) is not int
                or min(width, height) < 1
                or not image.is_file()
            ):
                raise ScreenError("Screen data is invalid.")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ScreenError("Could not read Screen.") from exc
        return Screen(identifier, name, (width, height), marker, image)

    def list(self) -> list[Screen]:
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
                        path, entry.stat(), lambda i=identifier: self.get(i)
                    )
                )
            except (OSError, ScreenError):
                continue
            paths.append(path)
        self._cache.keep_only(paths)
        return sorted(result, key=lambda screen: screen.name.casefold())

    def _name(self, name: str, own_id: str | None = None) -> str:
        name = name.strip()
        if not name or len(name) > 120:
            raise ScreenError("Enter a Screen name of up to 120 characters.")
        if any(
            s.id != own_id and s.name.casefold() == name.casefold() for s in self.list()
        ):
            raise ScreenError(f"A Screen named '{name}' already exists.")
        return name

    def _replace(self, path: Path, data: bytes) -> None:
        temporary = self.directory / f".{uuid.uuid4().hex}.tmp"
        try:
            temporary.write_bytes(data)
            temporary.replace(path)
            self._cache.forget(path)
        except OSError as exc:
            raise ScreenError(f"Could not save Screen: {exc}") from exc
        finally:
            temporary.unlink(missing_ok=True)

    def _write(self, screen: Screen) -> Screen:
        data = {
            "name": screen.name,
            "resolution": list(screen.resolution),
            "marker": screen.marker,
        }
        text = json.dumps(data, ensure_ascii=False, indent=2)
        self._replace(self._paths(screen.id)[0], text.encode("utf-8"))
        return screen

    def create(
        self, image: bytes, name: str, identifier: str | None = None
    ) -> Screen:
        resolution = _size(image)
        name = self._name(name)
        identifier = identifier or uuid.uuid4().hex
        metadata, path = self._paths(identifier)
        if metadata.exists() or path.exists():
            raise ScreenError("This Screen already exists.")
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ScreenError(f"Could not save Screen: {exc}") from exc
        self._replace(path, image)
        try:
            return self._write(Screen(identifier, name, resolution, None, path))
        except ScreenError:
            path.unlink(missing_ok=True)
            raise

    def update(
        self, identifier: str, *, name: str | None = None, marker: str | None = None
    ) -> Screen:
        """Rename the Screen or set its marker; an empty marker clears it."""
        screen = self.get(identifier)
        if name is not None:
            screen = replace(screen, name=self._name(name, identifier))
        if marker is not None:
            screen = replace(screen, marker=marker or None)
        return self._write(screen)

    def replace_image(self, identifier: str, image: bytes) -> Screen:
        screen = self.get(identifier)
        if _size(image) != screen.resolution:
            width, height = screen.resolution
            raise ScreenError(f"The new image must be {width} × {height}.")
        self._replace(screen.path, image)
        return screen

    def delete(self, identifier: str) -> None:
        self.get(identifier)
        metadata, image = self._paths(identifier)
        try:
            metadata.unlink()
            image.unlink()
        except OSError as exc:
            raise ScreenError(f"Could not delete Screen: {exc}") from exc
