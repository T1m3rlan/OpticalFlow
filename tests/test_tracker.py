import cv2
import numpy as np
import pytest

from conftest import render
from opticalflow.navigator import Attitude
from opticalflow.tracker import KeyframeTracker, wrap180

LEVEL = Attitude(0.0, 0.0, 0.0)


def shifted(img, dx, dy):
    m = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(img, m, (img.shape[1], img.shape[0]), borderMode=cv2.BORDER_REFLECT)


def tracker(**kw):
    kw.setdefault("work_width", 320)
    kw.setdefault("work_height", 240)
    return KeyframeTracker(500.0, (640, 480), **kw)


def test_first_frame_is_keyframe(texture):
    assert tracker().update(texture, LEVEL).keyframe


@pytest.mark.parametrize("dx,dy", [(5.3, 0), (0, -7.6), (-12.0, 9.5), (30.2, 20.7)])
def test_shift_sign_and_size(texture, dx, dy):
    tr = tracker()
    tr.update(texture, LEVEL)
    r = tr.update(shifted(texture, dx, dy), LEVEL)
    assert not r.keyframe
    # ux, uy — у px / f (f = 500 px вхідного кадру).
    assert r.ux * 500 == pytest.approx(dx, abs=0.1)
    assert r.uy * 500 == pytest.approx(dy, abs=0.1)
    assert r.quality > 0.2


def test_subpixel_accuracy_after_downscale(texture):
    errs = []
    for f in np.linspace(0, 1, 11):
        tr = tracker()
        tr.update(texture, LEVEL)
        r = tr.update(shifted(texture, 10 + f, -3 - f), LEVEL)
        errs += [r.ux * 500 - (10 + f), r.uy * 500 - (-3 - f)]
    assert max(map(abs, errs)) < 0.1


def test_measures_against_keyframe_not_previous(texture):
    tr = tracker()
    tr.update(texture, LEVEL)
    for i in range(1, 6):
        r = tr.update(shifted(texture, 4 * i, 0), LEVEL)
    assert r.ux * 500 == pytest.approx(20, abs=0.1)


@pytest.mark.parametrize("rotation,flip", [(0, False), (0, True), (90, False), (180, False), (270, True)])
def test_mount_rotation_maps_to_body_axes(rotation, flip):
    """Хоч як встановлена камера, рух уперед дає +uy, праворуч — −ux."""
    from conftest import make_texture

    world = make_texture(1200, 1200, seed=2)
    f, w, h = 300.0, 320, 240

    def cam_frame(north, east):
        img = render(world, f, w, h, north, east, 10.0, px_per_m=30.0, origin=(600, 600))
        # Камера встановлена з поворотом: «сирий» кадр повернутий назад відносно тіла.
        inv = {90: cv2.ROTATE_90_COUNTERCLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_CLOCKWISE}
        if rotation:
            img = cv2.rotate(img, inv[rotation])
        if flip:
            img = cv2.flip(img, 1)
        return img

    size = (h, w) if rotation in (90, 270) else (w, h)
    work = (240, 320) if rotation in (90, 270) else (320, 240)
    tr = KeyframeTracker(f, size, work[0], work[1], rotation, flip)
    tr.update(cam_frame(0, 0), LEVEL)
    r = tr.update(cam_frame(0.5, 0.0), LEVEL)
    assert r.uy * 10 == pytest.approx(0.5, abs=0.01) and abs(r.ux) < 1e-3
    r = tr.update(cam_frame(0.0, 0.3), LEVEL)
    assert -r.ux * 10 == pytest.approx(0.3, abs=0.01) and abs(r.uy) < 1e-3


@pytest.mark.parametrize("roll,pitch,yaw", [(8, 0, 0), (0, -10, 0), (6, 7, 0), (0, 0, 15), (5, -5, -12)])
def test_attitude_is_compensated(roll, pitch, yaw):
    """Нахил і поворот на місці не дають зсуву."""
    from conftest import make_texture

    world = make_texture(1600, 1600, seed=1)
    f, w, h = 300.0, 320, 240
    tr = KeyframeTracker(f, (w, h), 320, 240)
    args = dict(px_per_m=20.0, origin=(800, 800))
    tr.update(render(world, f, w, h, 0, 0, 20.0, **args), LEVEL)
    r = tr.update(render(world, f, w, h, 0, 0, 20.0, roll, pitch, yaw, **args), Attitude(roll, pitch, yaw))
    assert abs(r.ux) * 20 < 0.02 and abs(r.uy) * 20 < 0.02   # < 2 см з 20 м
    assert r.quality > 0.2


def test_large_yaw_change_is_measured_then_needs_new_keyframe():
    from conftest import make_texture

    world = make_texture(1600, 1600, seed=1)
    f, w, h = 300.0, 320, 240
    tr = KeyframeTracker(f, (w, h), 320, 240, max_yaw_deg=30)
    args = dict(px_per_m=20.0, origin=(800, 800))
    tr.update(render(world, f, w, h, 0, 0, 20.0, **args), LEVEL)
    r = tr.update(render(world, f, w, h, 0, 0, 20.0, yaw_deg=35.0, **args), Attitude(0, 0, 35.0))
    assert not r.keyframe and r.dyaw == 35.0
    assert abs(r.ux) * 20 < 0.03 and abs(r.uy) * 20 < 0.03   # вимір ще правильний
    assert tr.needs_new_keyframe(r)


def test_needs_new_keyframe(texture):
    tr = tracker(max_shift_frac=0.2)
    tr.update(texture, LEVEL)
    assert not tr.needs_new_keyframe(tr.update(shifted(texture, 60, 0), LEVEL))
    assert tr.needs_new_keyframe(tr.update(shifted(texture, 150, 0), LEVEL))
    noise = np.random.default_rng(5).integers(0, 255, texture.shape, dtype=np.uint8)
    assert tr.needs_new_keyframe(tr.update(noise, LEVEL))   # інша сцена — кореляції немає


def test_aspect_mismatch_rejected():
    with pytest.raises(ValueError):
        KeyframeTracker(500.0, (640, 480), 320, 320)


def test_wrap180():
    assert wrap180(350 - 10) == -20
    assert wrap180(10 - 350) == 20
