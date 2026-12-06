"""Калібрування: знаки компенсації нахилу і фокусна відстань.

Якщо камеру тільки обертати (без зміщення), картинка зсувається на
f·tan(Δкута). Порівнявши зсув у пікселях зі зміною кутів із FC, отримуємо
і знак, і фокусну відстань — від неї залежить масштаб усіх відстаней.

Як робити: FC підключений до Pi по USB, дрон у руках, камера дивиться на
далеку текстуровану сцену (земля з балкона, поле, з висоти ≥ 3 м).
Плавно нахиляйте дрон уперед-назад і вліво-вправо на 5–15°, обертаючи
навколо самої камери, без зсуву і без повороту по курсу. 20–30 секунд,
швидко (десятки градусів за секунду) — так точніше визначається затримка кутів.

  python3 -m opticalflow.calibrate -c config.toml
"""

from __future__ import annotations

import argparse
import logging
import math
import time

from .config import load_config
from .tracker import KeyframeTracker


def fit(samples: list[tuple[float, float]]) -> tuple[float, float] | None:
    """Пряма y = k·x через нуль. Повертає (k, r²)."""
    sxx = sum(x * x for x, _ in samples)
    if len(samples) < 20 or sxx < 1e-6:
        return None
    k = sum(x * y for x, y in samples) / sxx
    syy = sum(y * y for _, y in samples)
    resid = sum((y - k * x) ** 2 for x, y in samples)
    return k, 1.0 - resid / syy if syy > 0 else 0.0


def collect(tracker: KeyframeTracker, frames, min_quality: float):
    """frames: (кадр, {зсув_часу: Attitude}). Повертає {зсув: (пари тангажу, пари крену)},
    де пара — (tan Δкута, зсув кадру)."""
    key: dict | None = None
    out: dict[float, tuple[list, list]] = {}
    for gray, atts in frames:
        r = tracker.update(gray, None)   # без вирівнювання: міряємо «сирий» зсув
        if r.keyframe or key is None:
            key = atts
            continue
        ref = next(iter(atts))
        same_yaw = abs(atts[ref].yaw_deg - key[ref].yaw_deg) < 3
        if r.quality >= min_quality and same_yaw:
            for d, att in atts.items():
                pitch_s, roll_s = out.setdefault(d, ([], []))
                # Чисте обертання: uy = (f/f_ном)·tan(s_p·Δpitch), ux = −(f/f_ном)·tan(s_r·Δroll).
                pitch_s.append((math.tan(math.radians(att.pitch_deg - key[d].pitch_deg)), r.uy))
                roll_s.append((math.tan(math.radians(att.roll_deg - key[d].roll_deg)), r.ux))
        if tracker.needs_new_keyframe(r) or not same_yaw:
            tracker.set_keyframe(gray, None)
            key = atts
    return out


def estimate(pitch_s, roll_s, f_nominal: float):
    """(focal_px, sign_pitch, sign_roll, (k, r²) тангажу, (k, r²) крену) або None."""
    fp, fr = fit(pitch_s), fit(roll_s)
    if not fp or not fr:
        return None
    kp, kr = fp[0], fr[0]
    focal = (abs(kp) + abs(kr)) / 2 * f_nominal
    return focal, (1.0 if kp > 0 else -1.0), (-1.0 if kr > 0 else 1.0), fp, fr


def best_offset(samples: dict, f_nominal: float):
    """Зсув часу кутів з найкращою відповідністю (макс. найгіршого r²) і результат для нього."""
    best = None
    for d, (pitch_s, roll_s) in samples.items():
        res = estimate(pitch_s, roll_s, f_nominal)
        if res and (best is None or min(res[3][1], res[4][1]) > min(best[1][3][1], best[1][4][1])):
            best = (d, res)
    return best


OFFSETS = [round(-0.03 + 0.005 * i, 3) for i in range(23)]   # −30…+80 мс


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="opticalflow.calibrate")
    ap.add_argument("-c", "--config", default="config.toml")
    ap.add_argument("-t", "--seconds", type=float, default=30.0)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    import os

    from .camera import PiCamera
    from .msp import MspLink

    cfg = load_config(args.config if os.path.exists(args.config) else None)
    cfg.camera.focal_px = 0.0  # вимірюємо заново; поки що — оцінка з кута огляду
    cam = PiCamera(cfg.camera)
    f_nominal = cam.focal_px
    link = MspLink(cfg.msp.port, cfg.msp.baudrate, cfg.msp.slow_poll_every)
    link.start()
    tc = cfg.tracker
    # Без вирівнювання за кутами (att=None): міряємо «сирий» зсув від обертання.
    tracker = KeyframeTracker(f_nominal, cam.size, tc.work_width, tc.work_height,
                              cfg.camera.rotation, cfg.camera.flip,
                              min_quality=tc.min_quality, max_shift_frac=0.35)
    def frames():
        t_end = time.monotonic() + args.seconds
        while time.monotonic() < t_end:
            gray, t = cam.read()
            atts = {d: link.attitude_at(t + d, cfg.msp.max_age_s) for d in OFFSETS}
            if all(a is not None for a in atts.values()):
                yield gray, atts

    print(f"Нахиляйте дрон {args.seconds:.0f} с…")
    try:
        samples = collect(tracker, frames(), tc.min_quality)
    finally:
        cam.close()
        link.stop()

    best = best_offset(samples, f_nominal)
    if best is None:
        print("Замало даних: нахиляйте сильніше і довше, перевірте текстуру сцени.")
        return
    offset, (focal, sign_p, sign_r, (kp, r2p), (kr, r2r)) = best
    if offset in (OFFSETS[0], OFFSETS[-1]):
        print("УВАГА: зсув часу на межі діапазону — перевірте зв'язок з FC.")
    print(f"\nТангаж: масштаб {abs(kp):.3f}, r² = {r2p:.2f}")
    print(f"Крен:   масштаб {abs(kr):.3f}, r² = {r2r:.2f}")
    if min(r2p, r2r) < 0.9:
        print("УВАГА: r² < 0.9 — дані шумні (зсув замість обертання, вібрації, погана текстура).")
    if abs(abs(kp) - abs(kr)) / ((abs(kp) + abs(kr)) / 2) > 0.1:
        print("УВАГА: фокусні по осях різняться > 10% — перевірте rotation камери.")
    print("\nДопишіть у config.toml:")
    print(f"[camera]\nfocal_px = {focal:.1f}\n")
    print(f"[nav]\nattitude_sign_pitch = {sign_p:.1f}\nattitude_sign_roll = {sign_r:.1f}\n"
          f"attitude_offset_s = {offset:.3f}")


if __name__ == "__main__":
    main()
