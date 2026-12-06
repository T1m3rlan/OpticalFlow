import math
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def make_texture(h: int, w: int, seed: int = 0) -> np.ndarray:
    """Схожа на землю текстура: шум різних масштабів."""
    rng = np.random.default_rng(seed)
    img = np.zeros((h, w), np.float32)
    for scale in (2, 6, 18):
        small = rng.random((h // scale + 2, w // scale + 2)).astype(np.float32)
        img += cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)[:h, :w]
    img = cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX)
    return img.astype(np.uint8)


def render(world, f, w, h, north, east, height, roll_deg=0.0, pitch_deg=0.0, yaw_deg=0.0,
           px_per_m=1.0, origin=(0, 0)):
    """Кадр пінхол-камери над текстурою-землею (незалежна від коду модель).

    Рівень: x — схід, y — південь, z — вниз; текстура: px = origin + px_per_m·(схід, південь).
    Камера: x — праве крило, y — хвіст. Ніс угору → вісь на північ (−y);
    крен праворуч (праве крило вниз) → вісь на захід (−x); курс — за годинниковою.
    """
    p, r, y = math.radians(pitch_deg), math.radians(-roll_deg), math.radians(yaw_deg)
    rx = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]])
    ry = np.array([[math.cos(r), 0, math.sin(r)], [0, 1, 0], [-math.sin(r), 0, math.cos(r)]])
    rz = np.array([[math.cos(y), -math.sin(y), 0], [math.sin(y), math.cos(y), 0], [0, 0, 1]])
    k_inv = np.linalg.inv(np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1.0]]))
    s = px_per_m
    t = np.array([[s * height, 0, s * east + origin[0]],
                  [0, s * height, -s * north + origin[1]],
                  [0, 0, 1.0]])
    hmat = t @ rz @ rx @ ry @ k_inv   # пікселі кадру → пікселі текстури
    return cv2.warpPerspective(world, hmat, (w, h), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR)


@pytest.fixture
def texture():
    return make_texture(480, 640)
