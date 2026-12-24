"""Timeout-bounded ADB operations, independent of Qt."""

import re
import subprocess
from dataclasses import dataclass


class AdbError(Exception):
    """An ADB operation failed or returned an unexpected response."""


@dataclass(frozen=True)
class Device:
    serial: str
    state: str
    details: str = ""


class AdbClient:
    def __init__(self, executable: str = "adb", timeout: float = 8) -> None:
        self.executable = executable.strip() or "adb"
        self.timeout = timeout

    def _run(self, *args: str) -> bytes:
        try:
            result = subprocess.run(
                [self.executable, *args],
                capture_output=True,
                timeout=self.timeout,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except FileNotFoundError as exc:
            raise AdbError("ADB executable not found. Check its path.") from exc
        except subprocess.TimeoutExpired as exc:
            raise AdbError("ADB command timed out.") from exc
        except OSError as exc:
            raise AdbError(f"Could not run ADB: {exc}") from exc
        if result.returncode:
            raise AdbError(
                result.stderr.decode("utf-8", errors="replace").strip()
                or "ADB command failed."
            )
        return result.stdout

    @staticmethod
    def _serial(serial: str) -> str:
        if not serial or serial.startswith("-") or any(c.isspace() for c in serial):
            raise AdbError("Select a valid device first.")
        return serial

    @staticmethod
    def _address(host: str, port: int) -> str:
        host = host.strip()
        if (
            not host
            or host.startswith("-")
            or any(c.isspace() for c in host)
            or not 1 <= port <= 65535
        ):
            raise AdbError("Enter a valid host and port (1–65535).")
        return f"{host}:{port}"

    def devices(self) -> list[Device]:
        lines = (
            self._run("devices", "-l").decode("utf-8", errors="replace").splitlines()
        )
        devices = []
        for line in lines:
            parts = line.split(maxsplit=2)
            if len(parts) >= 2 and not line.startswith(("List of devices", "*")):
                devices.append(
                    Device(parts[0], parts[1], parts[2] if len(parts) > 2 else "")
                )
        return devices

    @staticmethod
    def _clean_output(raw: bytes) -> str:
        lines = [
            line.strip()
            for line in raw.decode("utf-8", errors="replace").splitlines()
            if line.strip() and not line.lstrip().startswith("*")
        ]
        return "\n".join(lines)

    def connect(self, host: str, port: int) -> str:
        response = self._clean_output(self._run("connect", self._address(host, port)))
        if not response.lower().startswith(("connected to ", "already connected to ")):
            raise AdbError(response or "ADB did not confirm the connection.")
        return response

    def disconnect(self, serial: str) -> str:
        serial = self._serial(serial)
        response = self._clean_output(self._run("disconnect", serial))
        if not response.lower().startswith("disconnected "):
            raise AdbError(response or "ADB did not confirm disconnection.")
        return response

    def info(self, serial: str) -> str:
        return (
            self._run(
                "-s", self._serial(serial), "shell", "getprop", "ro.product.model"
            )
            .decode("utf-8", errors="replace")
            .strip()
        )

    def resolution(self, serial: str) -> tuple[int, int]:
        text = self._run("-s", self._serial(serial), "shell", "wm", "size").decode(
            "utf-8", errors="replace"
        )
        matches = re.findall(r"(?:Physical|Override) size:\s*(\d+)x(\d+)", text)
        if not matches:
            raise AdbError("ADB returned an invalid screen size.")
        return tuple(map(int, matches[-1]))

    def screenshot(self, serial: str) -> bytes:
        return self._run("-s", self._serial(serial), "exec-out", "screencap", "-p")

    @staticmethod
    def _input_numbers(*values: int) -> None:
        if any(type(value) is not int or value < 0 for value in values):
            raise AdbError(
                "Input coordinates and duration must be non-negative integers."
            )

    def tap(self, serial: str, x: int, y: int) -> None:
        self._input_numbers(x, y)
        self._run("-s", self._serial(serial), "shell", "input", "tap", str(x), str(y))

    def press_key(self, serial: str, key: str) -> None:
        """Press an Android key, named as in `KEYCODE_BACK` without the prefix."""
        if not re.fullmatch(r"[A-Z0-9_]+", key):
            raise AdbError("Invalid key name.")
        self._run(
            "-s", self._serial(serial), "shell", "input", "keyevent", f"KEYCODE_{key}"
        )

    def swipe(
        self, serial: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int
    ) -> None:
        self._input_numbers(x1, y1, x2, y2, duration_ms)
        if duration_ms == 0:
            raise AdbError("Swipe duration must be positive.")
        self._run(
            "-s",
            self._serial(serial),
            "shell",
            "input",
            "swipe",
            *(str(value) for value in (x1, y1, x2, y2, duration_ms)),
        )
