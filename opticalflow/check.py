"""Перевірка заліза після встановлення: камера і зв'язок з польотним контролером.

  python3 -m opticalflow.check            # усе
  python3 -m opticalflow.check --camera   # лише камера
  python3 -m opticalflow.check --fc       # лише FC
"""

from __future__ import annotations

import argparse
import os
import time

from .config import Config, load_config

MSP_FC_VARIANT = 2
MSP_FC_VERSION = 3


def check_camera(cfg: Config) -> bool:
    print("== Камера")
    try:
        from .camera import PiCamera

        cam = PiCamera(cfg.camera)
    except Exception as e:  # noqa: BLE001 — показуємо будь-яку причину
        print(f"  ПОМИЛКА: {e}")
        print("  Перевірте шлейф (контактами до плати з обох боків) і dtoverlay у config.txt,")
        print("  перезавантажте Pi після install.sh.")
        return False
    try:
        t0 = time.monotonic()
        n = 0
        while time.monotonic() - t0 < 3.0:
            gray, _ = cam.read()
            n += 1
        fps = n / (time.monotonic() - t0)
        print(f"  кадр {gray.shape[1]}×{gray.shape[0]}, {fps:.1f} fps (потрібно ~{cfg.camera.fps})")
        print(f"  фокусна (до калібрування): {cam.focal_px:.1f} px")
        mean, std = float(gray.mean()), float(gray.std())
        print(f"  яскравість {mean:.0f}/255, контраст {std:.0f}")
        ok = fps > cfg.camera.fps * 0.8
        if not ok:
            print("  УВАГА: частота нижча за очікувану — перевірте живлення і радіатор.")
        if mean < 20 or std < 5:
            print("  УВАГА: кадр темний або однорідний — зніміть кришку, наведіть на текстуру.")
        return ok
    finally:
        cam.close()


def check_fc(cfg: Config) -> bool:
    print(f"== Польотний контролер ({cfg.msp.port}, {cfg.msp.baudrate})")
    try:
        from .msp import MspLink, decode_altitude, decode_attitude, MSP_ALTITUDE, MSP_ATTITUDE

        link = MspLink(cfg.msp.port, cfg.msp.baudrate, reply_timeout=0.2)
    except Exception as e:  # noqa: BLE001
        print(f"  ПОМИЛКА: не вдалося відкрити порт: {e}")
        return False
    try:
        variant = link.request(MSP_FC_VARIANT)
        if variant is None:
            print("  ПОМИЛКА: FC не відповідає.")
            print("  Перевірте: TX Pi → RX FC, RX Pi → TX FC, спільний GND; на цьому UART")
            print("  у Betaflight (Ports) увімкнено MSP на 115200; ls -l /dev/serial0 → ttyAMA0.")
            return False
        version = link.request(MSP_FC_VERSION)
        ver = ".".join(str(b) for b in version[:3]) if version else "?"
        print(f"  прошивка: {variant[:4].decode(errors='replace')} {ver}")
        att = link.request(MSP_ATTITUDE)
        alt = link.request(MSP_ALTITUDE)
        if att is None or alt is None:
            print("  ПОМИЛКА: немає відповіді на запит кутів або висоти.")
            return False
        a = decode_attitude(att)
        print(f"  кути: крен {a.roll_deg:.1f}°, тангаж {a.pitch_deg:.1f}°, курс {a.yaw_deg:.0f}°")
        print(f"  висота: {decode_altitude(alt):.2f} м")
        t0, n = time.monotonic(), 0
        while time.monotonic() - t0 < 1.0:
            n += link.request(MSP_ATTITUDE) is not None
        print(f"  частота опитування кутів: {n} Гц")
        if n < 50:
            print("  УВАГА: замало для точної компенсації нахилу (потрібно ≥ 50 Гц).")
        print("  Нахиліть дрон — кути мають змінюватися; підніміть на 1 м — висота теж.")
        return n >= 50
    finally:
        link._ser.close()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="opticalflow.check", description="Перевірка камери і FC")
    ap.add_argument("-c", "--config", default="config.toml")
    ap.add_argument("--camera", action="store_true", help="лише камера")
    ap.add_argument("--fc", action="store_true", help="лише польотний контролер")
    args = ap.parse_args(argv)
    cfg = load_config(args.config if os.path.exists(args.config) else None)
    both = not args.camera and not args.fc
    results = []
    if args.camera or both:
        results.append(check_camera(cfg))
    if args.fc or both:
        results.append(check_fc(cfg))
    print("\nУсе гаразд." if all(results) else "\nЄ проблеми — див. вище.")
    raise SystemExit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
