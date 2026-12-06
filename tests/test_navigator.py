import pytest

from opticalflow.config import NavConfig
from opticalflow.navigator import Navigator, body_to_world


def nav(**kw):
    return Navigator(NavConfig(min_height_m=1.0, **kw), min_quality=0.1)


def test_forward_and_right():
    n = nav()
    n.on_keyframe(0.0)
    s = n.update(1.0, -0.04, 0.1, 0.9, 500.0)   # з 500 м: 50 м уперед, 20 м праворуч
    assert s.north == pytest.approx(50.0) and s.east == pytest.approx(20.0)


def test_keyframe_yaw_rotates_to_world():
    n = nav()
    n.on_keyframe(90.0)   # курс на схід
    s = n.update(1.0, 0.0, 0.2, 0.9, 10.0)
    assert s.east == pytest.approx(2.0) and s.north == pytest.approx(0.0, abs=1e-9)


def test_positions_chain_across_keyframes():
    n = nav()
    n.on_keyframe(0.0)
    n.update(1.0, 0.0, 0.1, 0.9, 10.0)
    n.on_keyframe(0.0)
    s = n.update(2.0, 0.0, 0.1, 0.9, 10.0)
    assert s.north == pytest.approx(2.0)
    assert s.keyframes == 2


def test_lost_tracking_drops_fix():
    n = nav(lost_timeout_s=0.5)
    n.on_keyframe(0.0)
    assert n.update(1.0, 0, 0, 0.9, 10.0).valid
    assert n.update(1.3, 0, 0, 0.01, 10.0).valid          # ще в межах тайм-ауту
    assert not n.update(1.6, 0, 0, 0.01, 10.0).valid
    assert not n.update(1.7, 0, 0, 0.9, 10.0, attitude_ok=False).valid
    assert not n.update(1.8, 0, 0, 0.9, 0.2).valid        # висота поза діапазоном
    assert not n.update(1.9, 0, 0, 0.9, None).valid


def test_velocity():
    n = nav(velocity_tau_s=0.0)
    n.on_keyframe(0.0)
    n.update(0.0, 0, 0, 0.9, 10.0)
    s = n.update(0.5, 0.0, 0.1, 0.9, 10.0)
    assert s.v_north == pytest.approx(2.0)


def test_body_to_world():
    assert body_to_world(1.0, 0.0, 90.0) == pytest.approx((0.0, 1.0))
    assert body_to_world(0.0, 1.0, 0.0) == pytest.approx((0.0, 1.0))


def test_ground_mode_before_takeoff():
    n = nav(lost_timeout_s=0.5)
    n.on_keyframe(0.0)
    # На землі (0.05 м) і камера нічого не бачить — але фікс є, позиція 0.
    s = n.update(1.0, 0.3, 0.3, 0.0, 0.05)
    assert s.valid and (s.north, s.east) == (0.0, 0.0)
    assert n.update(2.0, 0, 0, 0.0, 0.05).valid
    # Злетіли, потім опустились нижче мінімуму без вимірів — фікс зникає.
    n.update(3.0, 0, 0, 0.9, 5.0)
    assert not n.update(4.0, 0, 0, 0.0, 0.5).valid


def test_coasting_continues_position_without_fix():
    n = nav(lost_timeout_s=0.5, coast_max_s=2.0, velocity_tau_s=0.0)
    n.on_keyframe(0.0)
    n.update(0.0, 0, 0, 0.9, 10.0)
    n.update(1.0, 0.0, 1.0, 0.9, 10.0)          # 10 м/с на північ
    s = n.update(1.5, 0, 0, 0.0, 10.0)           # трекінг зник
    assert s.north == pytest.approx(15.0)
    s = n.update(2.5, 0, 0, 0.0, 10.0)
    assert s.north == pytest.approx(25.0) and not s.valid
    s = n.update(3.5, 0, 0, 0.0, 10.0)           # понад coast_max_s — стоїмо
    assert s.north == pytest.approx(25.0)
    # Трекінг повернувся: облік від продовженої позиції.
    n.on_keyframe(0.0)
    s = n.update(3.6, 0.0, 0.1, 0.9, 10.0)
    assert s.north == pytest.approx(26.0) and s.valid


def test_no_coasting_when_disabled_or_on_ground():
    n = nav(coast_max_s=0.0, velocity_tau_s=0.0)
    n.on_keyframe(0.0)
    n.update(0.0, 0, 0, 0.9, 10.0)
    n.update(1.0, 0.0, 1.0, 0.9, 10.0)
    assert n.update(1.5, 0, 0, 0.0, 10.0).north == pytest.approx(10.0)
    g = nav()
    g.on_keyframe(0.0)
    assert g.update(1.0, 0, 0, 0.0, 0.05).north == 0.0
    assert g.update(2.0, 0, 0, 0.0, 0.05).north == 0.0
