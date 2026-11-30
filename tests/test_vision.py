import cv2
import numpy as np
import pytest

from slime_automation.vision.matching import MatchError, find_templates, load_png


def sample():
    rng = np.random.default_rng(42)
    image = rng.integers(0, 256, (50, 70, 3), dtype=np.uint8)
    return image, image[15:25, 21:33].copy()


def test_find_template_reports_bounds_center_and_score():
    image, template = sample()
    result = find_templates(image, {"button": template}, threshold=0.99)[0]
    assert result.name == "button"
    assert result.bounds == (21, 15, 12, 10)
    assert result.center == (27, 20)
    assert result.score >= 0.99


def test_roi_and_multiple_templates():
    image, template = sample()
    other = image[32:40, 45:54].copy()
    matches = find_templates(
        image,
        {"first": template, "second": other},
        roi=(40, 30, 20, 15),
        threshold=0.99,
    )
    assert [m.name for m in matches] == ["second"]
    assert matches[0].bounds == (45, 32, 9, 8)


def test_invalid_input_rejected():
    image, template = sample()
    for roi in [(0, 0, 0, 1), (-1, 0, 5, 5), (0, 0, 100, 10)]:
        with pytest.raises(MatchError):
            find_templates(image, {"button": template}, roi=roi)
    with pytest.raises(MatchError):
        find_templates(image, {"flat": np.zeros((5, 5, 3), dtype=np.uint8)})
    with pytest.raises(MatchError):
        find_templates(image, {"button": template}, threshold=1.1)
    with pytest.raises(MatchError):
        find_templates(image, {"button": template}, roi=(0, 0, 5, 5))


def test_png_loading_and_bad_files(tmp_path):
    image, _ = sample()
    path = tmp_path / "ภาพ.png"
    ok, data = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(data.tobytes())
    assert np.array_equal(load_png(path), image)
    path.write_bytes(b"bad")
    with pytest.raises(MatchError):
        load_png(path)


def test_multiscale_finds_resized_template_in_roi():
    rng = np.random.default_rng(123)
    template = rng.integers(0, 256, (40, 50, 3), dtype=np.uint8)
    reduced = cv2.resize(template, (40, 32), interpolation=cv2.INTER_AREA)
    image = rng.integers(0, 100, (100, 130, 3), dtype=np.uint8)
    image[45:77, 60:100] = reduced
    assert not find_templates(image, {"item": template}, threshold=0.95)
    match = find_templates(
        image,
        {"item": template},
        threshold=0.95,
        roi=(50, 35, 60, 50),
        multi_scale=True,
    )[0]
    assert match.bounds == (60, 45, 40, 32)
    assert match.scale == pytest.approx(0.8)


def test_multiscale_search_is_cooperatively_cancelled():
    image, template = sample()
    checks = []

    def cancelled():
        checks.append(True)
        return len(checks) > 3

    assert (
        find_templates(image, {"item": template}, multi_scale=True, cancelled=cancelled)
        == []
    )
    assert len(checks) == 4


def test_score_templates_preserves_negative_best_score():
    from slime_automation.vision.matching import score_templates
    template=np.array([[0,30,150],[50,240,80],[190,10,120]],dtype=np.uint8)
    template=np.repeat(template[:,:,None],3,axis=2)
    inverted=255-template
    result=score_templates(inverted,{'pattern':template})[0]
    assert result.name=='pattern'
    assert result.score < -0.99
    assert find_templates(inverted,{'pattern':template},threshold=0)==[]


def test_score_templates_respects_cancellation_and_bad_region():
    from slime_automation.vision.matching import score_templates
    image, template=sample()
    assert score_templates(image,{'one':template},cancelled=lambda: True)==[]
    with pytest.raises(MatchError):
        score_templates(image,{'one':template},roi=(0,0,0,4))
