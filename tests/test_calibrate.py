import math

import pytest

from conftest import make_texture, render
from opticalflow.calibrate import OFFSETS, best_offset, collect
from opticalflow.navigator import Attitude
from opticalflow.tracker import KeyframeTracker


def real_attitude(t):
    return 10 * math.sin(t * 2.3), 10 * math.sin(t * 3.1 + 0.5)   # roll, pitch


@pytest.mark.parametrize("sign_p,sign_r,true_offset", [(1.0, -1.0, 0.015), (-1.0, 1.0, -0.01)])
def test_finds_signs_focal_and_time_offset(sign_p, sign_r, true_offset):
    world = make_texture(2000, 2000, seed=11)
    f_true, w, h = 280.0, 320, 240
    frames = []
    for i in range(240):
        t = i / 30
        # Кадр з міткою t показує камеру в момент t + true_offset.
        roll, pitch = real_attitude(t + true_offset)
        img = render(world, f_true, w, h, 0, 0, 30.0, roll, pitch, 0.0, px_per_m=10.0, origin=(1000, 1000))
        # Кути «з FC» на момент t + d, у знаках FC (можуть відрізнятися від фізичних).
        atts = {}
        for d in OFFSETS:
            r, p = real_attitude(t + d)
            atts[d] = Attitude(-sign_r * r, sign_p * p, 0.0)
        frames.append((img, atts))
    f_nominal = 300.0   # оцінка з кута огляду — неточна
    tr = KeyframeTracker(f_nominal, (w, h), 320, 240, max_shift_frac=0.35)
    offset, (focal, sp, sr, (_, r2p), (_, r2r)) = best_offset(collect(tr, frames, 0.08), f_nominal)
    assert (sp, sr) == (sign_p, sign_r)
    assert focal == pytest.approx(f_true, rel=0.02)
    assert offset == pytest.approx(true_offset, abs=0.0051)
    assert min(r2p, r2r) > 0.95
