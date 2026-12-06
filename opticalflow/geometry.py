"""Геометрія камери: орієнтація з кутів FC і гомографія «вирівнювання».

Осі рівня (курс 0): x — схід, y — південь, z — вниз.
Осі камери (після rotation/flip): x — праве крило, y — хвіст, z — оптична вісь (вниз).

Кадр перепроєктовується на віртуальну камеру, що дивиться строго вниз
з курсом опорного кадру. Після цього між кадрами лишається чистий зсув:
нахил і поворот по курсу компенсовані, масштаб лінійний (h / f метрів на піксель).
"""

from __future__ import annotations

import math

import numpy as np


def rot_x(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def rot_y(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def rot_z(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def camera_rotation(roll_deg: float, pitch_deg: float, yaw_deg: float,
                    sign_roll: float = -1.0, sign_pitch: float = 1.0) -> np.ndarray:
    """Камера → рівень. Знаки задають, як кути FC відповідають нахилу камери:
    оптична вісь іде на північ при sign_pitch·pitch > 0 і на схід при sign_roll·roll > 0
    (для крену Betaflight «праве крило вниз» камера дивиться ліворуч, тому −1)."""
    return (rot_z(math.radians(yaw_deg))
            @ rot_x(sign_pitch * math.radians(pitch_deg))
            @ rot_y(sign_roll * math.radians(roll_deg)))


def intrinsics(f: float, width: int, height: int) -> np.ndarray:
    return np.array([[f, 0, width / 2], [0, f, height / 2], [0, 0, 1.0]])


def level_homography(k: np.ndarray, r_cam: np.ndarray, yaw_ref_deg: float) -> np.ndarray:
    """Пікселі реальної камери → пікселі віртуальної (вниз, курс yaw_ref)."""
    r_virt = rot_z(math.radians(yaw_ref_deg))
    return k @ r_virt.T @ r_cam @ np.linalg.inv(k)
