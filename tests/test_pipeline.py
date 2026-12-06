"""Повні прольоти над синтетичною землею з перспективною камерою."""

import math

import pytest

from conftest import make_texture, render
from opticalflow.config import Config
from opticalflow.main import Pipeline
from opticalflow.navigator import Attitude

F, W, H = 300.0, 320, 240


def fly(world, path, height, px_per_m, origin, cfg=None):
    pipe = Pipeline(cfg or Config(), F, (W, H))
    for i, (north, east, roll, pitch, yaw) in enumerate(path):
        frame = render(world, F, W, H, north, east, height, roll, pitch, yaw, px_per_m, origin)
        state, _ = pipe.process(frame, i / 30, Attitude(roll, pitch, yaw), height)
    return state


def test_500m_at_100m_with_wobble_and_turns():
    """500 м на північ з розгойдуванням ±8° і рисканням ±10°."""
    world = make_texture(5200, 1000, seed=7)
    n = 900
    path = [(500.0 * i / (n - 1), 0.0,
             8.0 * math.sin(i / 13.0 + 1.0), 8.0 * math.sin(i / 9.0), 10.0 * math.sin(i / 40.0))
            for i in range(n)]
    s = fly(world, path, 100.0, F / 100.0 / 0.9, (500, 5200 - 250))
    assert s.valid
    assert s.keyframes > 20
    assert s.north == pytest.approx(500.0, abs=2.5)   # < 0.5%
    assert abs(s.east) < 2.5


def test_500m_altitude_hover_has_no_drift():
    world = make_texture(1000, 1000, seed=4)
    path = [(0.0, 0.0, 5.0 * math.sin(i / 7), 5.0 * math.sin(i / 5), 0.0) for i in range(300)]
    s = fly(world, path, 500.0, F / 500.0, (500, 500))
    assert s.valid
    assert math.hypot(s.north, s.east) < 1.0   # < 1 м з 500 м
    assert s.keyframes == 1


def test_low_altitude_fast_flight():
    """2 м над землею, 6 м/с: опорні кадри міняються часто, але дистанція тримається."""
    world = make_texture(1400, 7000, seed=9)
    n = 300
    path = [(0.0, 60.0 * i / (n - 1) * 1.0, 0.0, 0.0, 90.0) for i in range(n)]   # летимо на схід
    s = fly(world, path, 2.0, F / 2.0 / 1.6, (300, 700))
    assert s.east == pytest.approx(60.0, rel=0.01)
    assert abs(s.north) < 0.6
