"""Позиція дрона з зсуву відносно опорного кадру.

Трекер уже вирівняв кадри (камера «строго вниз», курс опорного кадру), тож
зсув вмісту u (у px / f) лінійно пов'язаний з переміщенням: поки опорний
кадр видно, P_cur = P_key + h·(uy вперед, −ux праворуч) в осях курсу опорного кадру.
Політ вперед зсуває землю в кадрі донизу (+uy), праворуч — ліворуч (−ux).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .config import NavConfig


@dataclass
class Attitude:
    roll_deg: float
    pitch_deg: float
    yaw_deg: float


def body_to_world(fwd: float, right: float, yaw_deg: float) -> tuple[float, float]:
    y = math.radians(yaw_deg)
    c, s = math.cos(y), math.sin(y)
    return fwd * c - right * s, fwd * s + right * c


@dataclass
class NavState:
    north: float = 0.0
    east: float = 0.0
    v_north: float = 0.0
    v_east: float = 0.0
    height_m: float = 0.0
    quality: float = 0.0
    valid: bool = False
    measured: bool = False   # цей кадр дав вимір
    keyframes: int = 0


class Navigator:
    def __init__(self, cfg: NavConfig, min_quality: float = 0.08):
        self.cfg = cfg
        self.min_quality = min_quality
        self.state = NavState()
        self._key_n = self._key_e = 0.0
        self._key_yaw = 0.0
        self._last_good_t: float | None = None
        self._prev: tuple[float, float, float] | None = None   # (t, north, east)
        self.airborne = False   # висота хоч раз була в робочому діапазоні
        self._last_t: float | None = None
        self._coast_v = (0.0, 0.0)   # остання виміряна швидкість (північ, схід)

    def height_ok(self, h: float | None) -> bool:
        return h is not None and self.cfg.min_height_m <= h <= self.cfg.max_height_m

    def on_keyframe(self, yaw_deg: float) -> None:
        """Поточний кадр став опорним: його позиція — поточна оцінка."""
        self._key_n, self._key_e = self.state.north, self.state.east
        self._key_yaw = yaw_deg
        self.state.keyframes += 1

    def update(self, t: float, ux: float, uy: float, quality: float,
               height_m: float | None, attitude_ok: bool = True) -> NavState:
        s = self.state
        s.quality = quality
        s.height_m = height_m or 0.0
        if self.height_ok(height_m):
            self.airborne = True
        s.measured = attitude_ok and self.height_ok(height_m) and quality >= self.min_quality
        if not self.airborne and height_m is not None and height_m < self.cfg.min_height_m:
            # Ще не злітали: дрон стоїть на місці. Даємо фікс, щоб FC дозволив армінг
            # і запам'ятав «дім»; позиція не змінюється.
            s.v_north = s.v_east = 0.0
            self._coast_v = (0.0, 0.0)
            self._last_good_t = t
        elif s.measured:
            dn, de = body_to_world(uy * height_m, -ux * height_m, self._key_yaw)
            s.north, s.east = self._key_n + dn, self._key_e + de
            self._update_velocity(t)
            self._coast_v = (s.v_north, s.v_east)
            self._last_good_t = t
        elif (self.airborne and self._last_good_t is not None and self._last_t is not None
              and t - self._last_good_t <= self.cfg.coast_max_s):
            # Трекінг втрачено в польоті: продовжуємо позицію за останньою швидкістю.
            # Наступний опорний кадр отримає цю позицію, тож облік піде від неї.
            dt = t - self._last_t
            s.north += self._coast_v[0] * dt
            s.east += self._coast_v[1] * dt
        s.valid = self._last_good_t is not None and t - self._last_good_t <= self.cfg.lost_timeout_s
        if not s.valid:
            s.v_north = s.v_east = 0.0
            self._prev = None
        self._last_t = t
        return s

    def _update_velocity(self, t: float) -> None:
        s = self.state
        if self._prev is not None and t > self._prev[0]:
            dt = t - self._prev[0]
            vn = (s.north - self._prev[1]) / dt
            ve = (s.east - self._prev[2]) / dt
            alpha = dt / (self.cfg.velocity_tau_s + dt)
            s.v_north += alpha * (vn - s.v_north)
            s.v_east += alpha * (ve - s.v_east)
        self._prev = (t, s.north, s.east)
