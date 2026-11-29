"""Process-wide ownership of devices by automation workers."""

from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock


class DeviceBusyError(RuntimeError):
    """The selected device is already controlled by another worker."""


_guard = Lock()
_owned: set[str] = set()


class DeviceLocks:
    @contextmanager
    def acquire(self, serial: str) -> Iterator[None]:
        if not serial or serial != serial.strip():
            raise ValueError("An explicit device serial is required.")
        with _guard:
            if serial in _owned:
                raise DeviceBusyError("The selected device is already in use.")
            _owned.add(serial)
        try:
            yield
        finally:
            with _guard:
                _owned.remove(serial)
