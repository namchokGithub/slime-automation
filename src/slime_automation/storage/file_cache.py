"""Keep what was read from files until the files change."""

from collections.abc import Callable, Iterable
from os import stat_result
from pathlib import Path


class FileCache[T]:
    """Opening many small files on every click is slow, above all on Windows."""

    def __init__(self) -> None:
        self._values: dict[Path, tuple[tuple[int, int], T]] = {}

    def get(self, path: Path, stat: stat_result, read: Callable[[], T]) -> T:
        stamp = (stat.st_mtime_ns, stat.st_size)
        known = self._values.get(path)
        if known is not None and known[0] == stamp:
            return known[1]
        value = read()
        self._values[path] = (stamp, value)
        return value

    def forget(self, path: Path) -> None:
        """Read it again next time: two quick writes can have the same time."""
        self._values.pop(path, None)

    def keep_only(self, paths: Iterable[Path]) -> None:
        wanted = set(paths)
        self._values = {p: v for p, v in self._values.items() if p in wanted}
