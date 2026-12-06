import math

import pytest

from conftest import make_texture, render
from opticalflow.calibrate import collect, estimate
from opticalflow.navigator import Attitude
from opticalflow.tracker import KeyframeTracker


@pytest.mark.parametrize("true_sign_p,true_sign_r", [(1.0, -1.0), (-1.0, 1.0)])
def test_finds_signs_and_focal(true_sign_p, true_sign_r):
    world = make_texture(2000, 2000, seed=11)
    f_true, w, h = 280.0, 320, 240
    frames = []
    for i in range(200):
        roll = 10 * math.sin(i / 11)
        pitch = 10 * math.sin(i / 7 + 0.5)
        # FC може повідомляти кути з іншими знаками, ніж «фізичні» в рендері.
        img = render(world, f_true, w, h, 0, 0, 30.0, roll, pitch, 0.0, px_per_m=10.0, origin=(1000, 1000))
        fc_att = Attitude(-true_sign_r * roll, true_sign_p * pitch, 0.0)
        frames.append((img, fc_att))
    f_nominal = 300.0   # оцінка з кута огляду — неточна
    tr = KeyframeTracker(f_nominal, (w, h), 320, 240, max_shift_frac=0.35)
    pitch_s, roll_s = collect(tr, frames, 0.08)
    focal, sp, sr, (kp, r2p), (kr, r2r) = estimate(pitch_s, roll_s, f_nominal)
    assert (sp, sr) == (true_sign_p, true_sign_r)
    assert focal == pytest.approx(f_true, rel=0.02)
    assert min(r2p, r2r) > 0.95
