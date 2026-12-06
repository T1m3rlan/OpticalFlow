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


def test_telemetry_dropout_does_not_corrupt_position():
    """Кути пропали на 10 кадрів посеред польоту — хибних вимірів немає, позиція не стрибає."""
    world = make_texture(3000, 1400, seed=5)
    pipe = Pipeline(Config(), F, (W, H))
    n = 120
    for i in range(n):
        north = 0.2 * i
        roll, pitch = 4 * math.sin(i / 5), 4 * math.sin(i / 7)
        frame = render(world, F, W, H, north, 0.0, 20.0, roll, pitch, 0.0, 15.0, (700, 2800))
        att = None if 50 <= i < 60 else Attitude(roll, pitch, 0.0)
        s, _ = pipe.process(frame, i / 30, att, 20.0)
        if 50 <= i < 60:
            assert not s.measured
    # Пропуск (2 м руху) заповнено продовженням за швидкістю, позиція не стрибнула.
    assert s.north == pytest.approx(0.2 * (n - 1), abs=0.5)


def test_hover_with_yaw_spin_and_takeoff_flight_scenario():
    """Зліт в ANGLE → політ до точки → зависання, оператор крутить курс на 360°."""
    world = make_texture(3000, 3000, seed=6)
    origin = (1500, 2600)
    pipe = Pipeline(Config(), F, (W, H))
    t = 0.0
    frames = []
    # Зліт: на землі (0.05 м), потім набір до 50 м.
    for i in range(30):
        frames.append((0.0, 0.0, 0.0, 0.0, 0.0, 0.05))
    for i in range(60):
        frames.append((0.0, 0.0, 0.0, 0.0, 0.0, 1.0 + 49.0 * i / 59))
    # Політ на північ 200 м з нахилом уперед (ніс донизу = pitch < 0).
    for i in range(300):
        frames.append((200.0 * i / 299, 0.0, 2 * math.sin(i / 11), -12.0, 0.0, 50.0))
    # Зависання: курс робить повне коло, дрон хитається.
    for i in range(360):
        frames.append((200.0, 0.0, 3 * math.sin(i / 6), 3 * math.sin(i / 8), (i * 1.0) % 360, 50.0))
    for north, east, roll, pitch, yaw, height in frames:
        img = render(world, F, W, H, north, east, max(height, 0.5), roll, pitch, yaw, F / 50 / 1.2, origin)
        s, _ = pipe.process(img, t, Attitude(roll, pitch, yaw), height)
        t += 1 / 30
        if height < 1.0:
            assert s.valid   # на землі фікс є — FC дозволить армінг
    assert s.valid
    assert s.north == pytest.approx(200.0, abs=1.5)
    assert abs(s.east) < 1.5


def test_flight_over_water_gap_is_bridged_by_coasting():
    """Проліт над «водою» (однорідна смуга 60 м) на 15 м/с: позицію продовжує швидкість."""
    height, speed = 20.0, 15.0
    pxm = F / height
    world = make_texture(int(260 * pxm), 600, seed=8)
    origin = (300, world.shape[0] - 200)
    # Смуга «води» між 100 і 160 м на північ.
    y_top, y_bot = origin[1] - int(160 * pxm), origin[1] - int(100 * pxm)
    world[y_top:y_bot, :] = 120
    results = {}
    for coast in (0.0, 5.0):
        cfg = Config()
        cfg.nav.coast_max_s = coast
        pipe = Pipeline(cfg, F, (W, H))
        n = int(240 / speed * 30)
        lost = 0
        for i in range(n):
            north = 240.0 * i / (n - 1)
            frame = render(world, F, W, H, north, 0.0, height, 0.0, -8.0, 0.0, pxm, origin)
            s, _ = pipe.process(frame, i / 30, Attitude(0.0, -8.0, 0.0), height)
            lost += not s.valid
        results[coast] = (s.north, lost)
    assert results[5.0][1] > 30                       # фікс справді пропадав
    assert abs(results[0.0][0] - 240.0) > 25           # без продовження губимо прогалину
    assert results[5.0][0] == pytest.approx(240.0, abs=3.0)
