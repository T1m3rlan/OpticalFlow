"""Зсув поточного кадру відносно опорного.

1. Кадр зменшується, повертається/дзеркалиться так, щоб осі збігались з осями дрона.
2. За кутами з FC перепроєктовується на віртуальну камеру «строго вниз» з курсом
   опорного кадру (geometry.level_homography) — нахил і курс компенсовані.
3. Фазова кореляція з опорним кадром: спектр опорного рахується один раз,
   субпіксельний зсув — методом Форуша (Foroosh et al., 2002), похибка ~0.04 px.

Поточний кадр порівнюється не з попереднім, а з опорним: поки опорний видно,
похибка не накопичується. У зависанні дрейфу немає, а на великій висоті
один опорний кадр покриває сотні метрів землі.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .geometry import camera_rotation, intrinsics, level_homography

_ROTATE = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


@dataclass
class TrackResult:
    ux: float        # зсув вмісту праворуч відносно опорного, у тангенсах кута (px / f)
    uy: float        # зсув вмісту донизу, px / f
    quality: float   # 0..1, висота піку кореляції
    keyframe: bool   # опорного кадру не було — цей кадр став опорним (зсув нульовий)
    dyaw: float = 0.0  # зміна курсу відносно опорного кадру, градуси


class KeyframeTracker:
    def __init__(self, focal_px: float, input_size: tuple[int, int],
                 work_width: int = 320, work_height: int = 240,
                 rotation: int = 0, flip: bool = False,
                 sign_roll: float = -1.0, sign_pitch: float = 1.0,
                 min_quality: float = 0.08, max_shift_frac: float = 0.2,
                 max_yaw_deg: float = 60.0):
        in_w, in_h = input_size
        if abs(in_w / in_h - work_width / work_height) > 0.02:
            raise ValueError("Пропорції робочого розміру мають збігатися з кадром камери")
        self.resize_to = (work_width, work_height)
        self.rotation, self.flip = rotation, flip
        self.sign_roll, self.sign_pitch = sign_roll, sign_pitch
        self.min_quality = min_quality
        self.max_shift_frac = max_shift_frac
        self.max_yaw_deg = max_yaw_deg
        w, h = (work_height, work_width) if rotation in (90, 270) else (work_width, work_height)
        self.size = (w, h)
        self.focal = focal_px * work_width / in_w
        self._k = intrinsics(self.focal, w, h)
        self._window = cv2.createHanningWindow(self.size, cv2.CV_32F)
        self._key: np.ndarray | None = None
        self.keyframe_yaw = 0.0

    def reset(self) -> None:
        self._key = None

    def _prepare(self, gray: np.ndarray, att) -> np.ndarray:
        img = gray
        if img.shape[1] != self.resize_to[0] or img.shape[0] != self.resize_to[1]:
            img = cv2.resize(img, self.resize_to, interpolation=cv2.INTER_AREA)
        if self.flip:
            img = cv2.flip(img, 1)
        if self.rotation:
            img = cv2.rotate(img, _ROTATE[self.rotation])
        img = img.astype(np.float32)
        if att is not None:
            r = camera_rotation(att.roll_deg, att.pitch_deg, att.yaw_deg, self.sign_roll, self.sign_pitch)
            hmat = level_homography(self._k, r, self.keyframe_yaw)
            img = cv2.warpPerspective(img, hmat, self.size, flags=cv2.INTER_LINEAR,
                                      borderMode=cv2.BORDER_REPLICATE)
        img -= img.mean()
        return cv2.dft(img * self._window, flags=cv2.DFT_COMPLEX_OUTPUT)

    def set_keyframe(self, gray: np.ndarray, att) -> None:
        """att — Attitude (roll, pitch, yaw) або None (камера вважається рівною, курс 0)."""
        self.keyframe_yaw = att.yaw_deg if att is not None else 0.0
        self._key = self._prepare(gray, att)

    def update(self, gray: np.ndarray, att) -> TrackResult:
        """Зсув відносно опорного. Зміну курсу компенсує вирівнювання, тож кадр
        спершу вимірюється, а вже потім (needs_new_keyframe) стає опорним."""
        if self._key is None:
            self.set_keyframe(gray, att)
            return TrackResult(0.0, 0.0, 1.0, True)
        yaw = att.yaw_deg if att is not None else 0.0
        dx, dy, quality = phase_correlate(self._key, self._prepare(gray, att))
        return TrackResult(dx / self.focal, dy / self.focal, quality, False,
                           wrap180(yaw - self.keyframe_yaw))

    def needs_new_keyframe(self, r: TrackResult) -> bool:
        if r.keyframe:
            return False
        frac = max(abs(r.ux) * self.focal / self.size[0], abs(r.uy) * self.focal / self.size[1])
        return (r.quality < self.min_quality or frac > self.max_shift_frac
                or abs(r.dyaw) > self.max_yaw_deg)


def phase_correlate(key_spec: np.ndarray, cur_spec: np.ndarray) -> tuple[float, float, float]:
    """Зсув вмісту cur відносно key (пікселі) і висота піку (0..1)."""
    cross = cv2.mulSpectrums(cur_spec, key_spec, 0, conjB=True)
    re, im = cv2.split(cross)
    mag = cv2.magnitude(re, im) + 1e-12
    surface = cv2.idft(cv2.merge([re / mag, im / mag]), flags=cv2.DFT_REAL_OUTPUT | cv2.DFT_SCALE)
    _, peak, _, (px, py) = cv2.minMaxLoc(surface)
    h, w = surface.shape
    sx = _subpixel(surface[py, (px - 1) % w], peak, surface[py, (px + 1) % w])
    sy = _subpixel(surface[(py - 1) % h, px], peak, surface[(py + 1) % h, px])
    x, y = px + sx, py + sy
    if x > w / 2:
        x -= w
    if y > h / 2:
        y -= h
    return float(x), float(y), float(peak)


def _subpixel(left: float, center: float, right: float) -> float:
    """Метод Форуша: зсув піку з відношення бічного значення до центрального."""
    side, sign = (right, 1.0) if right > left else (left, -1.0)
    if side <= 0 or center <= 0:
        return 0.0
    return sign * side / (side + center)


def wrap180(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0
