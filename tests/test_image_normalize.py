import cv2
import numpy as np
import pytest

from slime_automation.engine.flow_builder import (
    lock_aspect,
    normalization_mode,
    validate_box,
)
from slime_automation.vision.matching import MatchError, decode_png
from slime_automation.vision.resize import (
    crop,
    decode_image,
    encode_png,
    is_lossy,
    resize_to,
)


def test_mode_same_scale_crop():
    assert normalization_mode((1280, 720), (1280, 720)) == "same"
    assert normalization_mode((1920, 1080), (1280, 720)) == "scale"
    assert normalization_mode((1296, 759), (1280, 720)) == "crop"


def test_lock_aspect():
    x, y, w, h = lock_aspect((10, 10, 400, 400), (1280, 720), (1296, 759))
    assert (x, y) == (10, 10)
    assert abs(w / h - 16 / 9) / (16 / 9) <= 0.01


def test_lock_aspect_stays_in_bounds():
    x, y, w, h = lock_aspect((1000, 600, 900, 900), (1280, 720), (1296, 759))
    assert x + w <= 1296 and y + h <= 759
    assert abs(w / h - 16 / 9) / (16 / 9) <= 0.01


def test_validate_box():
    with pytest.raises(ValueError):
        validate_box((0, 0, 1, 5), (1280, 720))
    with pytest.raises(ValueError):
        validate_box((1270, 0, 20, 20), (1280, 720))
    with pytest.raises(ValueError):
        validate_box((-1, 0, 20, 20), (1280, 720))
    validate_box((0, 0, 2, 2), (1280, 720))


def test_resize_and_encode():
    image = np.zeros((1080, 1920, 3), np.uint8)
    small = resize_to(image, (1280, 720))
    assert small.shape == (720, 1280, 3)
    assert resize_to(small, (1920, 1080)).shape == (1080, 1920, 3)
    assert decode_png(encode_png(small)).shape == small.shape


def test_crop():
    image = np.arange(100 * 50 * 3, dtype=np.uint8).reshape(50, 100, 3)
    assert crop(image, (10, 5, 20, 8)).shape == (8, 20, 3)


def test_decode_jpeg_and_lossy():
    image = np.full((40, 60, 3), 200, np.uint8)
    jpeg = cv2.imencode(".jpg", image)[1].tobytes()
    png = cv2.imencode(".png", image)[1].tobytes()
    assert decode_image(jpeg).shape == (40, 60, 3)
    assert is_lossy(jpeg)
    assert not is_lossy(png)
    with pytest.raises(MatchError):
        decode_image(b"not an image")
