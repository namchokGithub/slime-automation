import subprocess

import pytest

from slime_automation.adb.client import AdbClient, AdbError


def test_discovery_preserves_device_states(monkeypatch):
    def run(args, **kwargs):
        assert args == ["adb", "devices", "-l"]
        assert kwargs["timeout"] == 8
        return subprocess.CompletedProcess(
            args,
            0,
            b"List of devices attached\nserial device model:Phone\noff offline\n",
            b"",
        )

    monkeypatch.setattr(subprocess, "run", run)
    assert [(d.serial, d.state) for d in AdbClient().devices()] == [
        ("serial", "device"),
        ("off", "offline"),
    ]


def test_targeted_screenshot_and_resolution(monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        output = (
            b"Physical size: 1920x1080\nOverride size: 1280x720\n"
            if "wm" in args
            else b"png-data"
        )
        return subprocess.CompletedProcess(args, 0, output, b"")

    monkeypatch.setattr(subprocess, "run", run)
    client = AdbClient()
    assert client.resolution("device1") == (1280, 720)
    assert client.screenshot("device1") == b"png-data"
    assert all(call[1:3] == ["-s", "device1"] for call in calls)
    with pytest.raises(AdbError):
        client.screenshot("")


def test_errors_and_connection_failure(monkeypatch):
    def run(args, **kwargs):
        return subprocess.CompletedProcess(
            args, 0, b"failed to connect to host:5555", b""
        )

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(AdbError, match="failed to connect"):
        AdbClient().connect("host", 5555)

    def timeout(args, **kwargs):
        raise subprocess.TimeoutExpired(args, 8)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(AdbError, match="timed out"):
        AdbClient().devices()


def test_missing_adb_and_invalid_size(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError()

    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(AdbError, match="not found"):
        AdbClient().devices()

    def malformed(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, b"not a size", b"")

    monkeypatch.setattr(subprocess, "run", malformed)
    with pytest.raises(AdbError, match="invalid screen size"):
        AdbClient().resolution("device1")


def test_tap_and_swipe_target_explicit_device(monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", run)
    client = AdbClient()
    client.tap("serial-1", 120, 40)
    client.swipe("serial-1", 1, 2, 30, 40, 250)
    assert calls == [
        ["adb", "-s", "serial-1", "shell", "input", "tap", "120", "40"],
        [
            "adb",
            "-s",
            "serial-1",
            "shell",
            "input",
            "swipe",
            "1",
            "2",
            "30",
            "40",
            "250",
        ],
    ]
    with pytest.raises(AdbError):
        client.tap("", 1, 1)
    with pytest.raises(AdbError):
        client.swipe("serial-1", -1, 2, 3, 4, 100)


def test_connect_and_disconnect_ignore_daemon_startup_lines(monkeypatch):
    outputs = iter(
        [
            (
                b"* daemon not running. starting it now on port 5037 *\n"
                b"* daemon started successfully *\n"
                b"connected to 127.0.0.1:6610\n"
            ),
            b"* daemon started successfully *\ndisconnected 127.0.0.1:6610\n",
        ]
    )

    def run(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, next(outputs), b"")

    monkeypatch.setattr(subprocess, "run", run)
    client = AdbClient()
    assert client.connect("127.0.0.1", 6610) == "connected to 127.0.0.1:6610"
    assert client.disconnect("127.0.0.1:6610") == "disconnected 127.0.0.1:6610"
