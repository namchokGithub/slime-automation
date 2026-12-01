"""Experimental, read-only Windows OCR for retry counts."""

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

from slime_automation.vision.matching import MatchError, score_templates


def read_retry_count(screen, anchor, exhausted=None, *, cancelled=None):
    """Read Left: xN near its anchor, or return an explanation if uncertain."""
    if sys.platform != "win32":
        return None, "Windows OCR is unavailable on this platform."
    matches = score_templates(
        screen,
        {"retry label": anchor},
        multi_scale=True,
        min_scale=0.2,
        cancelled=cancelled,
    )
    if not matches or matches[0].score < 0.8:
        return None, "Retry label not found with sufficient confidence."
    x, y, width, height = matches[0].bounds
    screen_h, screen_w = screen.shape[:2]
    x0, y0 = max(0, x - width // 8), max(0, y)
    x1, y1 = min(screen_w, x + width * 2), min(screen_h, y + height)
    crop = screen[y0:y1, x0:x1].copy()
    blue, green, red = (crop[:, :, i].astype(np.int16) for i in range(3))
    red_text = (red > 100) & (red > green * 1.25) & (red > blue * 1.25)
    crop[red_text] = 0
    crop = cv2.resize(crop, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    ok, png = cv2.imencode(".png", crop)
    if not ok:
        raise MatchError("Could not prepare retry label for OCR.")
    if cancelled and cancelled():
        return None, "Canceled."
    script = Path(__file__).with_name("windows_ocr.ps1")
    try:
        with tempfile.TemporaryDirectory(prefix="slime-retry-ocr-") as directory:
            image_path = Path(directory) / "label.png"
            image_path.write_bytes(png.tobytes())
            environment = os.environ.copy()
            environment["SLIME_RETRY_OCR_IMAGE"] = str(image_path)
            command = (
                "& {\n"
                + script.read_text(encoding="utf-8")
                + "\n} $env:SLIME_RETRY_OCR_IMAGE"
            )
            result = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    command,
                ],
                capture_output=True,
                timeout=15,
                check=False,
                env=environment,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    except OSError, subprocess.TimeoutExpired:
        return None, "Windows OCR could not run or timed out."
    if result.returncode != 0:
        return None, "Windows OCR unavailable; check the English language pack."
    text = result.stdout.decode("utf-8", errors="replace").strip()
    if exhausted is not None and re.fullmatch(
        r"\s*Left\s*:\s*[xX×]\s*[oO]\s*", text, re.IGNORECASE
    ):
        zero_matches = score_templates(
            screen,
            {"zero": exhausted},
            multi_scale=True,
            min_scale=0.2,
            cancelled=cancelled,
        )
        if zero_matches:
            zero = zero_matches[0]
            zx, zy, _, _ = zero.bounds
            if (
                zero.score >= 0.95
                and abs(zx - x) <= width // 3
                and abs(zy - y) <= height // 2
                and abs(zero.scale - matches[0].scale) <= 0.04
            ):
                return (
                    0,
                    "OCR read O; the zero template matched at the label. Verify the screenshot.",
                )
    found = re.fullmatch(r"\s*Left\s*:\s*[xX×]\s*(\d{1,2})\s*", text, re.IGNORECASE)
    if not found or int(found.group(1)) > 20:
        return None, f"Unreadable count (OCR: {text[:80] or 'empty'})."
    return int(found.group(1)), "Experimental OCR; verify the number in the screenshot."
